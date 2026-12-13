import type { BenchmarkComparison, BenchmarkReport, TaskInfo } from '../../api/types'
import { benchmarkExportUrl } from '../../api/client'

const settingLabel = (setting?: string) => (setting === 'real' ? '实机' : setting === 'simulation' ? '仿真' : '未区分场景')
const beatsLabel: Record<string, string> = {
  higher: '高于原文该任务最高值',
  lower: '未超过原文该任务最高值',
  tie: '与原文该任务最高值相同',
  mixed: '不同任务上有高有低',
  unknown: '无法和原文任务对齐',
}
const relationLabel: Record<string, string> = {
  evaluated: '报告了结果',
  mentions: '只提到名称',
  cites_only: '只出现在施引里',
}

function Comparison({ item }: { item: BenchmarkComparison }) {
  if (item.beats === 'unknown') {
    return <li>{item.task}：后续 {item.follower_value}，{item.reason || '无法比较'}</li>
  }
  return <li>
    {item.task}（{settingLabel(item.setting)}）：后续 {item.follower_value}
    {item.seed_best && `，原文最高 ${item.seed_best}`}
    {item.seed_method && `（${item.seed_method}）`}
  </li>
}

function Group({ report, relation }: { report: BenchmarkReport; relation: string }) {
  const rows = (report.rows || []).filter(row => row.relation === relation)
  return <section className="panel space-y-4 p-5 sm:p-6">
    <h2 className="text-lg font-semibold text-slate-900">{relationLabel[relation] || relation}</h2>
    {!rows.length && <p className="text-sm text-slate-500">没有。</p>}
    {rows.map(row => <article key={`${row.paper_id || row.title}`} className="border-t border-slate-100 pt-4 first:border-0 first:pt-0">
      <h3 className="text-sm font-medium text-slate-900">
        {row.url ? <a className="text-blue-700 hover:underline" href={row.url} target="_blank" rel="noreferrer">{row.title}</a> : row.title}
      </h3>
      <p className="mt-1 text-xs text-slate-500">
        {[row.year, row.authors, relation === 'evaluated' ? beatsLabel[row.beats || 'unknown'] : ''].filter(Boolean).join(' · ')}
      </p>
      {(row.evidence || []).map((block, index) => <div key={index} className="mt-2 space-y-1 text-sm text-slate-700">
        {block.context_quote && <blockquote className="border-l-2 border-slate-200 pl-3">{block.context_quote}</blockquote>}
        {block.quote && <blockquote className="border-l-2 border-slate-200 pl-3">{block.quote}</blockquote>}
        {!!block.comparisons?.length && <ul className="list-disc space-y-1 pl-5">{block.comparisons.map((item, number) => <Comparison item={item} key={number} />)}</ul>}
      </div>)}
    </article>)}
  </section>
}

export default function BenchmarkResults({ task }: { task: TaskInfo }) {
  const report = task.results?.benchmark_report
  const stopped = task.status === 'failed' || task.status === 'cancelled'
  if (!report) {
    return <p className="panel p-5 text-sm text-slate-600" role="status">{stopped ? '本次追踪已停止，尚未生成对照。' : '对照结果生成后将在这里显示。'}</p>
  }
  const coverage = report.coverage
  return <div className="space-y-4">
    <section className="panel space-y-3 p-5 sm:p-6">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <h2 className="text-lg font-semibold text-slate-900">{report.name || '基准'} 的原文结果</h2>
        <a className="btn-secondary" href={benchmarkExportUrl(task.id)} download>导出对照 Markdown</a>
      </div>
      <p className="text-sm text-slate-600">
        种子论文：{report.seed?.url ? <a className="text-blue-700 hover:underline" href={report.seed.url} target="_blank" rel="noreferrer">{report.seed.title || report.seed.url}</a> : (report.seed?.title || report.source)}
      </p>
      <p className="text-sm text-slate-500">只统计名称和结果数字出现在同一段可用原文中的论文。引用本身不算评测。高低比较使用原文该任务的最高数字，仿真和实机分开；对不上任务或场景时不判断高低。</p>
      {report.seed_results?.length ? <div className="overflow-x-auto">
        <table className="w-full text-left text-sm">
          <thead><tr className="border-b border-slate-200 text-slate-500"><th className="py-2 pr-3">场景</th><th className="py-2 pr-3">任务</th><th className="py-2 pr-3">方法</th><th className="py-2">数值</th></tr></thead>
          <tbody>{report.seed_results.map((item, index) => <tr key={index} className="border-b border-slate-100">
            <td className="py-2 pr-3">{settingLabel(item.setting)}</td>
            <td className="py-2 pr-3">{item.task}</td>
            <td className="py-2 pr-3">{item.method || '—'}</td>
            <td className="py-2 tabular-nums">{item.value}</td>
          </tr>)}</tbody>
        </table>
      </div> : <p className="text-sm text-slate-500">来源文本里没有解析出带百分数的结果表。后续数字会被记录，但不会判断是否超过原文。</p>}
    </section>
    <Group report={report} relation="evaluated" />
    <Group report={report} relation="mentions" />
    <Group report={report} relation="cites_only" />
    {coverage && <section className="panel space-y-2 p-5 sm:p-6">
      <h2 className="text-lg font-semibold text-slate-900">覆盖</h2>
      <p className="text-sm text-slate-600">名称检索命中 {coverage.name_hits ?? 0} 篇。OpenAlex 施引共 {coverage.citation_total ?? 0} 篇，取回 {coverage.citation_returned ?? 0} 篇。读取了 {coverage.fulltext_checked ?? 0} 篇 arXiv HTML，{coverage.fulltext_unavailable ?? 0} 篇没有可用全文。</p>
      {coverage.citation_truncated && <p className="text-sm text-amber-800">施引超过本次上限，对照不完整。</p>}
      {!!coverage.warnings?.length && <ul className="list-disc space-y-1 pl-5 text-sm text-amber-800">{coverage.warnings.map(warning => <li key={warning}>{warning}</li>)}</ul>}
    </section>}
  </div>
}
