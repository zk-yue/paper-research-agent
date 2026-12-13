import { useState } from 'react'
import type { CandidateAction, IdeaCandidate, IdeaCitation, IdeaRun } from '../../api/ideas'
import type { PaperInfo } from '../../api/types'
import { filterPapers } from '../../lib/research'
import { pageOf } from '../../lib/conference'
import MarkdownContent from '../ui/MarkdownContent'

const levelLabels: Record<string, string> = {
  html: 'HTML 全文', pdf: 'PDF 全文', fulltext: '全文', abstract: '摘要', metadata: '元数据',
}

function Source({ title, url }: { title?: string; url?: string }) {
  return url && /^https?:\/\//i.test(url)
    ? <a href={url} target="_blank" rel="noreferrer" className="break-words font-medium text-blue-700 hover:underline">{title || url} ↗</a>
    : <span className="break-words font-medium">{title || '来源未提供'}</span>
}

function Quote({ entry }: { entry: IdeaCitation }) {
  return <div className="mt-2 text-sm">
    <Source title={entry.title || entry.source_id} url={entry.url} />
    <p className="text-xs text-slate-500">{[levelLabels[entry.level || ''] || entry.level, entry.section, entry.page && `第 ${entry.page} 页`].filter(Boolean).join(' · ')}</p>
    {entry.quote && <blockquote className="my-2 border-l-2 border-slate-200 pl-3 text-slate-600">{entry.quote}</blockquote>}
    {entry.comparison && <p className="text-slate-700">{entry.comparison}</p>}
  </div>
}

function CandidateCard({ candidate, ready, onAction }: {
  candidate: IdeaCandidate; ready: boolean; onAction: (action: CandidateAction, id: string) => void
}) {
  const budget = candidate.query_budget
  const round = budget?.per_round[budget.round]
  const fields = [
    ['核心主张', candidate.claim], ['研究价值', candidate.significance], ['预期机制', candidate.mechanism],
    ['筛选依据', candidate.rationale], ['最强反对意见', candidate.counterargument],
    ['首个实验', candidate.experiment], ['对照基线', candidate.baseline], ['判定指标', candidate.metrics], ['所需资源', candidate.resources],
  ]
  return <article className="rounded-xl border border-slate-200 p-4 sm:p-5">
    <h4 className="flex items-baseline gap-2 font-semibold text-slate-900"><span className="font-mono text-xs text-slate-500">{candidate.id}</span>{candidate.title}</h4>
    {round && <p className="mt-2 text-xs text-slate-500">
      第 {budget?.round} 轮 · 已查 {round.queries_used} 条 · {round.finished ? '已结束' : `本轮剩余 ${round.queries_remaining} 条`}
    </p>}
    <dl className="mt-3 space-y-2 text-sm">{fields.map(([label, value]) => value &&
      <div key={label} className="grid gap-1 sm:grid-cols-[5rem_1fr]"><dt className="font-medium text-slate-500">{label}</dt><dd className="whitespace-pre-line text-slate-700">{value}</dd></div>
    )}</dl>
    {!!candidate.inspiration?.length && <details className="mt-3">
      <summary className="cursor-pointer text-sm font-medium text-slate-700">构思依据（{candidate.inspiration.length} 条原文）</summary>
      {candidate.derivation && <p className="my-2 text-sm">{candidate.derivation}</p>}
      {candidate.inspiration.map((entry, i) => <Quote key={i} entry={entry} />)}
    </details>}
    {!!candidate.evidence_deficits?.length && <div className="mt-3 rounded-lg bg-amber-50 p-3 text-sm text-amber-900">
      <h5 className="font-medium">有待核实的证据</h5><ul className="ml-5 mt-1 list-disc">{candidate.evidence_deficits.map((gap, i) => <li key={i}>{gap}</li>)}</ul>
    </div>}
    {!!candidate.objections?.length && <details className="mt-3"><summary className="cursor-pointer text-sm text-slate-700">审查意见</summary>
      <ul className="ml-5 mt-2 list-disc text-sm text-slate-600">{candidate.objections.map((objection, i) => <li key={i}>{objection}</li>)}</ul>
    </details>}
    {!!candidate.venue_matches?.length && <div className="mt-3">
      <h5 className="text-sm font-medium text-slate-700">目标会议</h5>
      <ul className="space-y-2">{candidate.venue_matches.map((venue, i) => <li key={i} className="text-sm">
        <Source title={venue.id || venue.name} url={venue.scope_url} /> {venue.reason}
        {venue.paper && <p className="mt-1 text-xs text-slate-500">近期同类论文 · <Source title={venue.paper.title} url={venue.paper.url} /> {venue.paper.year}</p>}
      </li>)}</ul>
    </div>}
    {candidate.selection_note && <p className="mt-2 text-sm text-slate-500">{candidate.selection_note}</p>}
    {!!candidate.next_queries?.length && <details className="mt-3"><summary className="cursor-pointer text-sm text-slate-700">下一轮建议查询</summary>
      <ul className="ml-5 mt-2 list-disc text-sm text-slate-600">{candidate.next_queries.map((q, i) => <li key={i}>{q}</li>)}</ul>
    </details>}
    {!!candidate.closest_work?.length && <details className="mt-3">
      <summary className="cursor-pointer text-sm font-medium text-slate-700">最相近工作与差异（{candidate.closest_work.length}）</summary>
      <ul className="divide-y divide-slate-100">{candidate.closest_work.map((work, i) => <li key={i} className="py-1"><Quote entry={work} /></li>)}</ul>
    </details>}
    {candidate.verdict !== 'rejected' && <div className="mt-4 flex flex-wrap gap-2">
      <button className={candidate.verdict === 'shortlisted' ? 'btn-primary' : 'btn-secondary'} disabled={!ready} onClick={() => onAction('deepen', candidate.id)}>
        {candidate.verdict === 'shortlisted' ? '展开实验提案' : '按待核实假设展开提案'}
      </button>
      <button className="btn-secondary" disabled={!ready} onClick={() => onAction('extend', candidate.id)}>追加一轮查重</button>
    </div>}
  </article>
}

const diagnostics: Record<string, string> = { success: '成功', empty: '零命中', skipped: '跳过', error: '来源失败', no_reference_metadata: '缺少引用信息', no_seed_ids: '缺少种子论文编号', unverified: '未核实引文关系' }

function ResearchRecord({ run }: { run: IdeaRun }) {
  const { research, evidence, venues } = run
  const screening = Object.entries(research?.screening_batches ?? {})
  return <section className="panel space-y-4 p-5">
    <h3 className="font-semibold text-slate-900">调研依据</h3>
    {research?.map_coverage && <p className="text-sm text-slate-600">进入构思的论文 {research.map_coverage.selected} 篇，{research.map_coverage.mapped} 篇有核实过的地图引文。{research.map_coverage.missing > 0 && `其余 ${research.map_coverage.missing} 篇缺少可核实的引文，其中 ${research.map_coverage.metadata_only} 篇仅有元数据。`}</p>}
    {!!research?.gaps?.length && <ul className="list-disc rounded-lg bg-amber-50 py-3 pr-3 pl-7 text-sm text-amber-900">{research.gaps.map((gap, i) => <li key={i}>{gap}</li>)}</ul>}
    {!!research?.map?.length && <details>
      <summary className="cursor-pointer text-sm font-medium">研究现状（{research.map.length}）</summary>
      <div className="mt-3 space-y-4">{research.map.map((row, i) => <article key={i} className="border-l-2 border-blue-100 pl-4 text-sm">
        <h5 className="font-semibold text-slate-800">{row.problem}</h5>
        {row.method && <p className="mt-1">方法 · {row.method}</p>}
        {row.evaluation && <p className="mt-1">评测 · {row.evaluation}</p>}
        {row.conditions && <p className="mt-1">实验条件 · {row.conditions}</p>}
        {row.finding && <p className="mt-1">发现 · {row.finding}</p>}
        {row.failure && <p className="mt-1">失败或反例 · {row.failure}</p>}
        {row.limitation && <p className="mt-1">局限 · {row.limitation}</p>}
        <Quote entry={row} />
      </article>)}</div>
    </details>}
    {!!research?.synthesis?.themes?.length && <details>
      <summary className="cursor-pointer text-sm font-medium">跨论文归纳（{research.synthesis.mapped_rows} 条研究记录）</summary>
      {research.synthesis.themes.map(theme => <article key={theme.id} className="mt-3 border-l-2 border-blue-100 pl-4 text-sm">
        <h5 className="font-medium">{theme.problem || theme.method}</h5>
        <p>{[theme.conditions, theme.finding, theme.failure, theme.conflict].filter(Boolean).join(' · ')}</p>
        <details className="mt-1"><summary className="cursor-pointer text-xs text-slate-500">查看相关原文（{theme.map_ids.length} 条）</summary>
          {research.map?.filter(row => row.map_id && theme.map_ids.includes(row.map_id)).map(row => <Quote key={row.map_id} entry={row} />)}
        </details>
      </article>)}
    </details>}
    {run.budget?.rounds && run.budget?.queries_per_round && <p className="text-xs text-slate-500">候选初筛预算 · 每项最多 {run.budget.rounds} 轮，每轮最多 {run.budget.queries_per_round} 条查询</p>}
    {screening.length > 0 && <details>
      <summary className="cursor-pointer text-sm font-medium">论文分批初筛进度</summary>
      <ul className="mt-2 space-y-1 text-sm text-slate-600">{screening.map(([key, batch]) => {
        const [candidate, round] = key.split('/')
        const completed = Math.ceil(batch.screened / batch.batch_size)
        const total = Math.ceil(batch.total / batch.batch_size)
        return <li key={key}>{candidate} 第 {round} 轮 · 已初筛 {batch.screened}/{batch.total} 篇 · 已完成 {completed}/{total} 批</li>
      })}</ul>
    </details>}
    {research?.references && <details>
      <summary className="cursor-pointer text-sm font-medium">引文追踪（{research.references.source_ids?.length || 0} 篇）</summary>
      {research.references.diagnostics?.map((row, i) => <p key={i} className="mt-2 text-xs text-slate-600">{row.source} · {diagnostics[row.status || ''] || row.status}{row.error && ` · ${row.error}`}</p>)}
    </details>}
    {research?.nearest_references && <details>
      <summary className="cursor-pointer text-sm font-medium">最相近工作的引文追踪</summary>
      {Object.entries(research.nearest_references).map(([key, trace]) => <div key={key} className="mt-2 text-sm">
        <p className="text-slate-600">{key} · 从 {trace.seed_ids.length} 篇论文出发</p>
        {trace.diagnostics?.map((d, i) => <p key={i} className="text-xs text-slate-500">{d.variant === 'citing' ? '引用它们的后续论文' : '它们引用的参考文献'} · {diagnostics[d.status || ''] || d.status}{d.count != null && ` · ${d.count} 篇`}{d.truncated && ' · 达到返回上限'}</p>)}
        {trace.retained?.map(id => {
          const paper = evidence?.find(p => p.id === id)
          return <p key={id}><Source title={paper?.title || id} url={paper?.url} /></p>
        })}
      </div>)}
    </details>}
    {!!research?.queries?.length && <details>
      <summary className="cursor-pointer text-sm font-medium">查重记录（{research.queries.length}）</summary>
      <ul className="mt-2 divide-y divide-slate-100">{research.queries.map((q, i) => <li key={i} className="py-3 text-sm">
        <p className="text-xs text-slate-500">{[q.candidate_id, q.round ? `第 ${q.round} 轮` : '', q.cached ? '复用查询' : '', q.checked_at].filter(Boolean).join(' · ')}</p>
        <p className="my-1 break-words font-medium">{q.query}</p>
        {q.diagnostics?.map((d, j) => <p key={j} className="text-xs text-slate-600">{d.source} · {diagnostics[d.status || ''] || d.status}{d.count != null && ` · ${d.count} 篇`}{d.pages_fetched != null && ` · 已取 ${d.pages_fetched} 页`}{d.page != null && ` · 第 ${d.page} 页`}{d.truncated && ' · 达到返回上限'}{d.error && ` · ${d.error}`}</p>)}
      </li>)}</ul>
    </details>}
    {!!evidence?.length && <details>
      <summary className="cursor-pointer text-sm font-medium">论文证据库（{evidence.length}）</summary>
      <ol className="mt-3 space-y-4">{evidence.map(p => <li key={p.id} className="text-sm">
        <span className="mr-2 font-mono text-xs text-slate-500">{p.id}</span><Source title={p.title} url={p.url} />
        <span className="ml-2 text-xs text-slate-500">{levelLabels[p.level || ''] || p.level}</span>
        {!!p.passages?.length && <details className="mt-1 text-xs text-slate-600"><summary className="cursor-pointer">原文摘录（{p.passages.length}）</summary>
          {p.passages.map((excerpt, i) => <blockquote key={i} className="my-2 border-l-2 border-slate-200 pl-3"><p className="font-medium">{[excerpt.section, excerpt.page && `第 ${excerpt.page} 页`].filter(Boolean).join(' · ')}</p>{excerpt.text}</blockquote>)}
        </details>}
      </li>)}</ol>
    </details>}
    {venues && <details>
      <summary className="cursor-pointer text-sm font-medium">目标会议依据</summary>
      <div className="mt-2 space-y-3 text-sm">
        {venues.catalog?.url && <Source title={venues.catalog.version || 'CCF 官方目录'} url={venues.catalog.url} />}
        {venues.venues?.map(v => <div key={v.id}><Source title={v.name || v.id} url={v.scope_url} /> <span className="text-xs text-slate-500">{v.category}</span>
          {v.scope && <p className="mt-1 text-slate-600">{v.scope}</p>}
          <ul className="mt-1 list-disc pl-5">{v.papers?.map((p, i) => <li key={i}><Source title={p.title} url={p.url} /> {p.year}</li>)}</ul>
        </div>)}
        {venues.gaps?.map((gap, i) => <p key={i} className="text-amber-800">{gap}</p>)}
      </div>
    </details>}
  </section>
}

function MatchedPapers({ report, papers }: { report: NonNullable<IdeaRun['conference_report']>; papers: PaperInfo[] }) {
  const [requestedPage, setPage] = useState(1)
  const [representativesOnly, setRepresentativesOnly] = useState(false)
  const representatives = new Set(report.conference_paper_ids || [])
  const allIds = report.matched_paper_ids ?? [...representatives]
  const ids = representativesOnly ? [...representatives] : allIds
  const hits = filterPapers(papers, '', 'original', ids)
  const { page, pages, rows } = pageOf(hits, requestedPage, 20)
  return <details className="mt-4 border-t border-slate-100 pt-4 text-sm">
    <summary className="cursor-pointer font-medium text-slate-800">
      {report.matched_paper_ids ? '查看会内匹配论文' : '查看会内代表论文'}（{allIds.length} 篇）
    </summary>
    {report.matched_paper_ids && representatives.size > 0 && <label className="mt-3 flex items-center gap-2 text-slate-600">
      <input type="checkbox" checked={representativesOnly} onChange={e => { setPage(1); setRepresentativesOnly(e.target.checked) }} />
      仅显示代表论文（{representatives.size} 篇）
    </label>}
    <ul className="mt-2 divide-y divide-slate-100">{rows.map(({ paper, index }) => <li className="flex items-baseline gap-2 py-2" key={paper.conference_paper_id}>
      <span className="shrink-0 font-mono text-xs text-slate-500">{index + 1}</span>
      <div><Source title={paper.title} url={paper.url} />
        {representatives.has(paper.conference_paper_id || '') && <span className="ml-2 text-xs text-slate-500">代表论文</span>}
      </div>
    </li>)}</ul>
    {!ids.length && <p className="text-slate-500">本专题尚未匹配到会内论文。</p>}
    {ids.length > hits.length && <p className="text-amber-800">还有 {ids.length - hits.length} 条引用未能在当前目录中定位。</p>}
    {pages > 1 && <nav className="mt-3 flex items-center gap-3" aria-label="专题匹配论文分页">
      <button className="btn-secondary" disabled={page === 1} onClick={() => setPage(page - 1)}>上一页</button>
      <span className="text-xs text-slate-500">{page} / {pages}</span>
      <button className="btn-secondary" disabled={page === pages} onClick={() => setPage(page + 1)}>下一页</button>
    </nav>}
  </details>
}

export default function IdeaResults({ run, busy, papers, onAction }: {
  run: IdeaRun; busy: boolean; papers?: PaperInfo[]; onAction: (action: CandidateAction, id: string) => void
}) {
  const candidates = run.candidates || []
  const groups = [['shortlisted', '入围想法'], ['uncertain', '待核实'], ['rejected', '已淘汰']] as const
  return <>
    {run.conference_report?.markdown && <section className="panel p-5 sm:p-6">
      <h3 className="font-semibold text-slate-900">专题调研 · {run.conference_report.focus}</h3>
      <MarkdownContent text={run.conference_report.markdown} />
      <MatchedPapers report={run.conference_report} papers={papers || []} />
    </section>}
    {groups.map(([value, label]) => {
      const items = candidates.filter(c => c.verdict === value)
      if (value === 'shortlisted') items.sort((a, b) => (b.priority || 0) - (a.priority || 0) || (b.closest_work?.length || 0) - (a.closest_work?.length || 0) || a.id.localeCompare(b.id))
      if (!items.length) return null
      return <section className="panel space-y-3 p-5" key={value}>
        <h3 className="font-semibold text-slate-900">{label} · {items.length}</h3>
        {items.map(c => <CandidateCard key={c.id} candidate={c} ready={run.status === 'done' && !busy} onAction={onAction} />)}
      </section>
    })}
    {run.status === 'done' && !candidates.some(c => c.verdict === 'shortlisted') &&
      <p className="rounded-lg bg-amber-50 p-4 text-sm text-amber-900">本次没有入围想法。请查看筛选依据和证据缺口。</p>}
    {run.proposal?.markdown && <section className="panel p-5 sm:p-7"><h3 className="font-semibold text-slate-900">实验提案 {run.proposal.candidate_id}</h3><MarkdownContent text={run.proposal.markdown} /></section>}
    {!!run.previous_proposals?.length && <section className="panel space-y-3 p-5">
      <h3 className="font-semibold text-slate-900">历史提案</h3>
      {run.previous_proposals.map((version, i) => version.proposal?.markdown && <details key={version.operation_id}>
        <summary className="cursor-pointer text-sm text-slate-700">版本 {i + 1} · {version.candidate_id}</summary><MarkdownContent text={version.proposal.markdown} />
      </details>)}
    </section>}
    {(run.research || run.evidence?.length || run.venues) ? <ResearchRecord run={run} /> : null}
  </>
}
