# 同步工具与证据台账

在源码仓库根目录运行下列示例。在其他项目中，用 `python /实际技能目录/scripts/research.py` 替换 `python -m backend.session`，保留当前工作目录。用 Python 3.11+ 安装 Skill 目录下 `requirements.txt` 的依赖。读取 PDF 以外的命令只需 requests。安装了 Python 包的环境也可用 `paper-research-session`。

工具从进程环境读取可选的 `OPENALEX_API_KEY`。检索词和引文标识会发往学术索引，全文请求只向 arXiv 发送论文编号。私密课题先抽象成公开检索词。勿把整篇原文、私有任务或密钥提交到版本库。

```bash
run=outputs/example
python -m backend.session "$run" init "机器人如何保持已建立的接触" --branches task mechanism counter
python -m backend.session "$run" search '"cable routing" manipulation' 'wire routing robot' --branch task --exact
python -m backend.session "$run" search '"tactile" "cable routing"' --year-from 2010 --branch mechanism --pages 2
python -m backend.session "$run" list --round Q01 --limit 40 --offset 0
python -m backend.session "$run" list P001 P002 --abstract
python -m backend.session "$run" trace P001 P002 --branch citation
python -m backend.session "$run" read P001 P002 --full --match method failure limitation
python -m backend.session "$run" search '"cable routing" risk robot' --branch counter --exact
python -m backend.session "$run" status
```

按实际返回值替换示例编号。每条命令结束即返回 JSON，status 的 outstanding_searches 区分历史错误与仍需补查的查询，possible_duplicates 仅提示同名冲突。失败查看 stderr 和退出码。单写者顺序调用。init 要求新目录，已有目录用 status 续查。session.json 留存每个 Q 轮次的查询、时间、来源、页数、截断、错误、P 编号与新增集合。list 分页，默认 50。再用 list --match cable rope wire 扫描所有轮次的题名和摘要（任一字面子串，忽略大小写，替换为本题词汇），避免漏掉标题不含任务词的工作。注意 rope 与 RoPE 等同形异义。命令无需轮询。

- search 每个字符串是独立查询。arXiv 查询词以 AND 连接，布尔替代项要拆开，保留双引号约束短语。默认两源，每源每式 25 条一页，可传 --sources arxiv 或 openalex，--limit 1..100，--pages 1..3，--budget 1..180 秒。默认稀疏命中时放宽短语，较大配额另补当年。--exact 禁用这两种补充，索引仍有分词差异。查最新时另做当年和已知关键标题检索。起始年默认为 1900，上界和具体日期需自行筛选。
- trace 向 OpenAlex 查一跳参考与施引，各至多返回 20 条。种子缺标识时先按标题补检。import FILE --branch seeds 接收旧 task.json（含原始筛选池）或原始文献数组。只将可信原始摘要放入 abstract，勿用机器转述补齐。可从会议官方目录整理 title、url、paper_id、doi、openalex_id、abstract、published_date。导入不等于在线查重。
- read 默认只读摘要或已有快照。--full 尝试 arXiv HTML，失败显示降级原因。--pdf FILE 指定单篇已核对标题、版本的本地文件。--match 在段落编号、节名和正文按任一子串查，按篇用 --offset 和 --limit 翻页。sources/Pxxx.json 保存完整可寻址段落。补检带来新版本后重新 read。编号前缀与全局 P 编号相同。

完整调研时，先在运行目录写 `review.json`，再运行 `python -m backend.session "$run" check --export`。下例仅说明结构，引文与编号必须换成该次 read 返回的原文。screening 按相同理由分组，每篇至多一次。role 可为 direct、adjacent、pending、exclude。claims 只来自前两组。ideas 不需要时用空数组。

```json
{
  "scope": "定义、起止日期、纳排规则和查证范围",
  "limitations": "尚未解决的来源与证据缺口",
  "stopping": "为什么本轮可以停止，什么发现会重开",
  "screening": [{"role":"direct","papers":["P001"],"reason":"覆盖目标任务和失败机制"}],
  "claims": [{"id":"E1","passage":"P001-h2-1","quote":"原文中连续且足以支撑结论的短摘录","claim":"原文可支持的有限事实"}],
  "ideas": [{
    "id":"I1","title":"研究问题","hypothesis":"可证伪的方向性预测","mechanism":"输入与决策如何变化",
    "basis":["E1"],"neighbors":[{"claim":"E1","overlap":"最强重叠","delta":"差异或无差异"}],
    "checks":["Q04"],"baseline":"最强公平对照","objection":"替代解释","falsifier":"撤回条件",
    "decision":"hold","rationale":"证据缺口如何影响取舍"
  }]
}
```

checks 引用实际用来找反例的 search 轮次。advance 表示优先研究，至少需要直接依据、两个不同来源作品、一条全文近邻证据及可用查重记录。hold 表示证据不足，reject 表示放弃。无近邻或没有可核验依据的猜想写入局限，不凑候选。check --export 成功会生成或更新 evidence.md。加入新轮次、复验失败或导出内容变更时原表会移至 evidence.previous-*.md。修改来源或台账后重新核验，只交付最后一次成功返回的 export。校验检查连续原文（至少 12 字符）、编号、撤稿标志、段落层级和查重记录。主会话还要人工验证语义蕴含、各文献独立性、数字单位与条件、近邻强弱及检索充分性。
