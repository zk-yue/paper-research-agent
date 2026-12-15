"""Verify the session author's citations and decision packet, without semantic scoring."""

from collections import Counter
from html import escape
from urllib.parse import urlsplit

from .corpus import load, summary
from .evidence import fingerprint
from .metadata import compact_title_key
from .sources import grounded_quote
from .storage import json_path


def require(condition, message):
    if not condition:
        raise ValueError(message)


def strings(obj, fields, context):
    require(isinstance(obj, dict), f"{context}: expected an object")
    for key in fields.split():
        require(isinstance(obj.get(key), str) and obj[key].strip(), f"{context}: missing {key}")


def array(obj, key, *, optional=False):
    value = obj.get(key)
    require(isinstance(value, list) and (optional or value), f"Expected list: {key}")
    return value


def refs(obj, key, allowed):
    items = array(obj, key)
    for item in items:
        require(isinstance(item, str) and item in allowed, f"{key}: unknown reference {item}")
    require(len(set(items)) == len(items), f"{key}: duplicate references")
    return items


def usable(record):
    return any(d["status"] in ("success", "empty") for d in record["diagnostics"])


def verify(root, data, review):
    strings(review, "scope limitations stopping", "review")
    papers = data["papers"]
    rounds = {r["id"]: r for r in data["rounds"]}
    branches = {r["branch"] for r in rounds.values() if usable(r)}
    gaps = [b for b in data["branches"] if b not in branches]
    warnings = [f"{r['id']} {w}" for r in rounds.values() for w in r["warnings"]]
    if gaps:
        warnings.append(f"分支没有可用检索或导入记录 {gaps}")
    roles = {}
    for group in array(review, "screening", optional=True):
        strings(group, "role reason", "screening")
        require(group["role"] in ("direct", "adjacent", "exclude", "pending"), "Unknown role")
        for pid in refs(group, "papers", papers):
            require(pid not in roles, f"{pid}: conflicting screening decisions")
            roles[pid] = group["role"]
    sources, claims = {}, {}
    for entry in array(review, "claims", optional=True):
        strings(entry, "id passage quote claim", "claim")
        cid = entry["id"]
        key = entry["passage"]
        pid = key.split("-", 1)[0]
        require(cid not in claims, f"{cid}: duplicate claim")
        require(roles.get(pid) in ("direct", "adjacent"), f"{cid}: {pid} not selected")
        paper = papers[pid]
        require(not paper.get("is_retracted"), f"{cid}: flagged paper {pid}")
        if pid not in sources:
            source = load(json_path(root / "sources", pid))
            require(
                source["id"] == pid and source["identity"] == fingerprint(paper),
                f"{pid}: stale source, read again",
            )
            sources[pid] = source
            warnings.extend(f"{pid} {w}" for w in source["warnings"])
        passage = sources[pid]["passages"].get(key)
        require(
            passage and grounded_quote(entry["quote"], passage), f"{cid}: quote mismatch at {key}"
        )
        require(passage["kind"] != "related_work", f"{cid}: check the cited original paper")
        level = "abstract" if passage["kind"] == "abstract" else sources[pid]["level"]
        claims[cid] = {**entry, "paper": pid, "level": level, "location": passage}
    decisions = {}
    for idea in array(review, "ideas", optional=True):
        strings(
            idea,
            "id title hypothesis mechanism baseline objection falsifier decision rationale",
            "idea",
        )
        iid = idea["id"]
        require(iid not in decisions, f"{iid}: duplicate candidate")
        require(idea["decision"] in ("advance", "hold", "reject"), f"{iid}: invalid decision")
        decisions[iid] = idea["decision"]
        basis = refs(idea, "basis", claims)
        neighbors = []
        for neighbor in array(idea, "neighbors"):
            strings(neighbor, "claim overlap delta", iid)
            require(neighbor["claim"] in claims, f"{iid}: unknown neighbor")
            neighbors.append(neighbor["claim"])
        searched = refs(idea, "checks", rounds)
        require(all(rounds[q]["mode"] == "search" for q in searched), f"{iid}: cite search rounds")
        credible = any(usable(rounds[q]) for q in searched)
        if not credible:
            warnings.append(f"{iid} 查重来源不可用")
        if idea["decision"] == "advance":
            require(credible, f"{iid}: no usable counter-search")
            require(
                len(
                    {
                        compact_title_key(papers[claims[c]["paper"]]["title"])
                        for c in basis + neighbors
                    }
                )
                >= 2,
                f"{iid}: need independent papers",
            )
            require(
                any(claims[c]["level"] in ("html", "pdf") for c in neighbors),
                f"{iid}: no full-text neighbor evidence",
            )
            require(
                any(roles[claims[c]["paper"]] == "direct" for c in basis),
                f"{iid}: no direct evidence",
            )
    return {
        "coverage": summary(data),
        "screened": dict(Counter(roles.values())),
        "unscreened": len(papers) - len(roles),
        "cited": len(sources),
        "cited_fulltext": len(
            {c["paper"] for c in claims.values() if c["level"] in ("html", "pdf")}
        ),
        "claim_levels": dict(Counter(c["level"] for c in claims.values())),
        "decisions": decisions,
        "warnings": warnings,
    }, claims


def link(label, url):
    text = escape(" ".join(label.split())).replace("[", "\\[").replace("]", "\\]")
    if not url or urlsplit(url).scheme not in ("http", "https"):
        return text
    return f"[{text}](<{url.replace('>', '%3E').replace('<', '%3C')}>)"


def render(data, review, result, claims):
    coverage = result["coverage"]
    duplicates = "、".join(" / ".join(pair) for pair in coverage["possible_duplicates"]) or "无"
    lines = [
        f"# {data['topic']} · 证据与决策记录",
        review["scope"],
        f"共 {coverage['rounds']} 轮，{coverage['raw']} 条记录，按当前标识去重后 {coverage['unique']} 条。"
        f"引用 {result['cited']} 篇，未登记筛选 {result['unscreened']} 条。"
        "摘录检查仅验证文本和出处。候选均为待检验假设。",
        f"实际引用正文 {result['cited_fulltext']} 篇。按相同来源与查询检查，仍待补检 {len(coverage['outstanding_searches'])} 项。"
        f"同题名待核 {duplicates}。下方历史诊断保留失败与重查记录。",
        review["limitations"],
        review["stopping"],
    ]
    roles = {"direct": "直接相关", "adjacent": "相邻", "pending": "待核", "exclude": "排除"}
    lines.append(" · ".join(f"{roles[role]} {count}" for role, count in result["screened"].items()))
    for idea in review["ideas"]:
        lines.extend(
            [
                f"## {idea['id']} · {idea['title']} ({idea['decision']})",
                idea["hypothesis"],
                idea["mechanism"],
                "依据 " + ", ".join(idea["basis"]) + " · 查重 " + ", ".join(idea["checks"]),
            ]
        )
        for neighbor in idea["neighbors"]:
            lines.append(f"- {neighbor['claim']}　{neighbor['overlap']} {neighbor['delta']}")
        for label, key in (
            ("对照", "baseline"),
            ("反对意见", "objection"),
            ("证伪条件", "falsifier"),
            ("取舍", "rationale"),
        ):
            lines.append(f"**{label}**　{idea[key]}")
    lines.append("## 逐条证据")
    for cid, claim in claims.items():
        p = claim["location"]
        pid = claim["paper"]
        paper = data["papers"][pid]
        location = p["section"] + (f" p.{p['page']}" if p["page"] else "")
        lines.extend(
            [
                f"### {cid} · {pid} · {link(paper['title'], paper.get('url'))}",
                claim["claim"],
                f"{claim['level']} · {claim['passage']} · {link(location, p['url'])}",
                "> " + escape(" ".join(claim["quote"].split())),
            ]
        )
    lines.append("## 检索日志")
    for r in data["rounds"]:
        lines.append(
            f"### {r['id']} · {r['branch']} · {r['at']}\n\n"
            f"原始 {r['raw']}，命中 {len(r['hits'])}，新增 {len(r['added'])}。"
            + (" 种子 " + ", ".join(r["seeds"]) if "seeds" in r else "")
        )
        for d in r["diagnostics"]:
            lines.append(
                f"- {d['source']} {d.get('variant', '')} {d.get('year_from', r.get('year_from', ''))} "
                f"· {d.get('query', '')} · {d['status']} {d['count']}/{d.get('total', '?')}"
                + ("（截断）" if d.get("truncated") else "")
            )
    if result["warnings"]:
        lines.extend(["## 覆盖警告", *("- " + w for w in result["warnings"])])
    lines.append("## 筛选依据")
    for group in review["screening"]:
        heading = f"{roles[group['role']]} · {len(group['papers'])} 篇 · {group['reason']}"
        entries = []
        for pid in group["papers"]:
            paper = data["papers"][pid]
            title = link(paper["title"], paper.get("url"))
            entries.append(f"- {pid}　{title}")
        lines.append(
            f"<details><summary>{escape(heading)}</summary>\n\n"
            + "\n".join(entries)
            + "\n\n</details>"
        )
    return "\n\n".join(lines) + "\n"
