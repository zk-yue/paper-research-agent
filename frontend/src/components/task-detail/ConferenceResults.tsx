import type { TaskInfo } from '../../api/types'
import { conferenceExportUrl } from '../../api/client'
import MarkdownContent from '../ui/MarkdownContent'

const sourceLabels: Record<string, string> = {
  official_proceedings: '官方论文集',
  official_accepted: '官方录用名单',
  bibliographic_index: '书目索引',
}

export default function ConferenceResults({ task, showTheme }: {
  task: TaskInfo
  showTheme: (id: string) => void
}) {
  const directory = task.results?.proceedings
  const trends = task.results?.conference_trends
  const stopped = task.status === 'failed' || task.status === 'cancelled'
  return <div className="space-y-4">
    {directory && <section className="panel space-y-3 p-5 sm:p-6">
      <div className="flex flex-wrap items-center justify-between gap-2">
        <h2 className="text-lg font-semibold text-slate-900">目录覆盖</h2>
        {directory.source_url && /^https?:\/\//i.test(directory.source_url) &&
          <a className="text-sm text-blue-700 hover:underline" href={directory.source_url} target="_blank" rel="noreferrer">{sourceLabels[directory.source_kind] || '目录来源'} ↗</a>}
      </div>
      <p className="text-sm text-slate-600">
        {directory.coverage === 'complete' ? '完整收录' : '部分收录'} · 已收录 {directory.paper_count} 篇
        {directory.expected_count != null && ` / 来源目录 ${directory.expected_count} 篇`}
        {' · '}含摘要 {directory.abstract_count} 篇
      </p>
      {!!directory.warnings?.length && <ul className="list-disc space-y-1 pl-5 text-sm text-amber-800">
        {directory.warnings.map(warning => <li key={warning}>{warning}</li>)}
      </ul>}
    </section>}
    {trends ? <>
      {!!trends.themes?.length && <section className="panel space-y-3 p-5 sm:p-6">
        <h2 className="text-lg font-semibold text-slate-900">当届研究热点</h2>
        <p className="text-sm text-slate-500">已归类 {trends.classified_count} / {trends.total_papers} 篇。点击主题可查看对应论文，占比按已收录的全部论文计算。</p>
        <ul className="space-y-2">{trends.themes.map(theme => <li key={theme.id}>
          <button className="w-full rounded-md p-2 text-left hover:bg-blue-50" onClick={() => showTheme(theme.id)}>
            <span className="flex flex-wrap justify-between gap-2 text-sm">
              <span className="font-medium text-blue-700">{theme.title}</span>
              <span className="tabular-nums text-slate-600">{theme.count} 篇 · {(theme.share * 100).toFixed(1)}%</span>
            </span>
            <span className="mt-1.5 block h-1.5 overflow-hidden rounded bg-slate-100" aria-hidden="true">
              <span className="block h-full rounded bg-blue-500" style={{ width: `${Math.min(100, Math.max(0, theme.share * 100))}%` }} />
            </span>
          </button>
        </li>)}</ul>
      </section>}
      <section className="panel p-5 sm:p-6">
        <div className="flex flex-wrap items-center justify-between gap-3">
          <h2 className="text-lg font-semibold text-slate-900">会议趋势报告</h2>
          <a className="btn-secondary" href={conferenceExportUrl(task.id)} download>导出趋势 Markdown</a>
        </div>
        <MarkdownContent text={trends.markdown} />
      </section>
    </> : <p className="panel p-5 text-sm text-slate-600" role="status">
      {stopped ? '本次研究已停止，尚未生成趋势报告。' : '趋势报告生成后将在这里显示。'}
    </p>}
  </div>
}
