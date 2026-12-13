import { useEffect, useRef, useState } from 'react'
import { useLocation, useSearchParams } from 'react-router-dom'
import { changeIdea, createIdea, getIdea, ideaExportUrl, listIdeas } from '../../api/ideas'
import type { CandidateAction, IdeaRun, IdeaStatus, IdeaSummary } from '../../api/ideas'
import type { TaskInfo } from '../../api/types'
import IdeaResults from './IdeaResults'

const statusLabels: Record<IdeaStatus, string> = {
  queued: '已排队', waiting: '等待检索', running: '构思中', done: '已完成',
  failed: '失败', cancelled: '已停止', interrupted: '已中断',
}
const active = (status: IdeaStatus) => ['waiting', 'queued', 'running'].includes(status)
const message = (error: unknown) => error instanceof Error ? error.message : '与服务端的连接失败'

function RunDetail({ taskId, id, updatedAt, papers, reloadList }: {
  taskId: string; id: string; updatedAt?: string; papers: TaskInfo['papers']; reloadList: () => void
}) {
  const [run, setRun] = useState<IdeaRun>()
  const [revision, setRevision] = useState(0)
  const [loadingError, setLoadingError] = useState('')
  const [actionError, setActionError] = useState('')
  const [busy, setBusy] = useState(false)
  const lock = useRef(false)

  useEffect(() => {
    const controller = new AbortController()
    let timer: ReturnType<typeof setTimeout>
    async function load() {
      try {
        const latest = await getIdea(taskId, id, controller.signal)
        if (controller.signal.aborted) return
        setRun(latest)
        setLoadingError('')
      } catch (error) {
        if (!controller.signal.aborted) {
          setLoadingError(message(error))
          timer = setTimeout(load, 8000)
        }
      }
    }
    void load()
    return () => { controller.abort(); clearTimeout(timer) }
  }, [taskId, id, updatedAt, revision])

  async function act(action: CandidateAction | 'resume' | 'cancel', candidate?: string) {
    if (lock.current) return
    lock.current = true
    setBusy(true)
    setActionError('')
    try {
      await changeIdea(taskId, id, action, candidate)
      setRun(await getIdea(taskId, id))
    } catch (error) {
      setActionError(message(error))
    } finally {
      setRevision(n => n + 1)
      reloadList()
      lock.current = false
      setBusy(false)
    }
  }

  return <>
    {loadingError && <p className="error-banner" role="alert">{loadingError} <button className="underline" onClick={() => setRevision(n => n + 1)}>刷新作业</button></p>}
    {actionError && <p className="error-banner" role="alert">{actionError}</p>}
    {run ? <>
      <section className="panel p-5">
        <div className="flex flex-wrap items-start justify-between gap-3">
          <div>
            <h3 className="font-semibold text-slate-900">{statusLabels[run.status]} <span className="ml-2 font-mono text-xs font-normal text-slate-500">{run.id}</span></h3>
            <p className="mt-2 text-sm text-slate-600" aria-live="polite">{run.message || run.stage}</p>
            {run.focus && <p className="mt-1 text-sm text-slate-500">{run.focus}</p>}
          </div>
          <div className="flex flex-wrap gap-2">
            {active(run.status) && <button className="btn-secondary" disabled={busy} onClick={() => void act('cancel')}>停止构思</button>}
            {['interrupted', 'failed', 'cancelled'].includes(run.status) && <button className="btn-primary" disabled={busy} onClick={() => void act('resume')}>从检查点继续</button>}
            {(run.status === 'done' || !!run.conference_report?.markdown || !!run.candidates?.length || !!run.research && Object.keys(run.research).length > 0) &&
              <a className="btn-secondary" download href={ideaExportUrl(taskId, id)}>{run.conference_report ? '导出专题 Markdown' : '导出 Markdown'}</a>}
          </div>
        </div>
        {run.error && <p role="alert" className="mt-3 text-sm text-red-700">{run.error}</p>}
      </section>
      <IdeaResults run={run} busy={busy} papers={papers} onAction={(action, candidate) => void act(action, candidate)} />
    </> : !loadingError && <p className="text-sm text-slate-500">正在读取构思作业…</p>}
  </>
}

export default function IdeaWorkspace({ task, selectedPapers, onSelectPapers }: {
  task: TaskInfo; selectedPapers: Set<number>; onSelectPapers: () => void
}) {
  const [params, setParams] = useSearchParams()
  const location = useLocation()
  const [runs, setRuns] = useState<IdeaSummary[]>()
  const [listError, setListError] = useState('')
  const [revision, setRevision] = useState(0)
  const [focus, setFocus] = useState('')
  const [allPapers, setAllPapers] = useState(false)
  const [submitting, setSubmitting] = useState(false)
  const [error, setError] = useState<string>(location.state?.ideaNotice || '')
  const lock = useRef(false)
  const activeId = params.get('idea') || runs?.[0]?.id || ''
  const conference = task.search_mode === 'conference'
  const ready = task.status === 'completed'
  const canStart = ready || task.status === 'pending' || task.status === 'running'
  const useSelection = ready && selectedPapers.size > 0 && !allPapers
  const requestedFocuses = (task.conference_focuses || []).filter(item => !runs?.some(run => run.focus === item))

  useEffect(() => {
    const controller = new AbortController()
    let timer: ReturnType<typeof setTimeout>
    async function poll() {
      let delay = 10000
      try {
        const rows = await listIdeas(task.id, controller.signal)
        if (controller.signal.aborted) return
        if (rows.some(row => active(row.status))) delay = 4000
        setRuns(rows)
        setListError('')
      } catch (error) {
        if (!controller.signal.aborted) setListError(message(error))
      }
      if (!controller.signal.aborted) timer = setTimeout(poll, delay)
    }
    void poll()
    return () => { controller.abort(); clearTimeout(timer) }
  }, [task.id, revision])

  function select(id: string) {
    setParams(previous => {
      const next = new URLSearchParams(previous)
      next.set('tab', 'ideas')
      next.set('idea', id)
      return next
    })
  }

  async function start() {
    if (lock.current || !canStart || (conference && !focus.trim())) return
    lock.current = true
    setSubmitting(true)
    setError('')
    try {
      const indices = useSelection ? [...selectedPapers].sort((a, b) => a - b) : []
      const result = await createIdea(task.id, conference ? undefined : indices, focus.trim())
      setFocus('')
      select(result.idea_id)
    } catch (error) {
      setError(message(error))
    } finally {
      lock.current = false
      setSubmitting(false)
      setRevision(n => n + 1)
    }
  }

  return <div className="space-y-4">
    <section className="panel space-y-4 p-5 sm:p-6">
      <h2 className="text-lg font-semibold text-slate-900">{conference ? '追加研究专题' : '从当前研究构思想法'}</h2>
      <label className="block text-sm font-medium text-slate-700">{conference ? '专题名称或研究问题' : <>构思方向 <span className="font-normal text-slate-500">（可选）</span></>}
        <textarea className="mt-2 block w-full rounded-lg border border-slate-200 px-3 py-2 text-sm font-normal" rows={2}
          placeholder={conference ? '例如，视觉语言动作模型的跨场景泛化' : '例如，关注现有机器人策略在未见材料上的失败条件'}
          value={focus} onChange={event => setFocus(event.target.value)} />
      </label>
      <div className="flex flex-wrap items-center gap-3 text-sm">
        {conference ? <span className="text-slate-500">{ready ? '结合当届论文与会外文献，独立调研此专题并构思候选想法。' : canStart ? '专题会在会议趋势生成后开始调研。' : '会议研究已停止。'}</span> : ready && selectedPapers.size > 0 ? <label>
          核心论文 <select className="ml-2 rounded border border-slate-200 p-1" value={useSelection ? 'selected' : 'all'} onChange={e => setAllPapers(e.target.value === 'all')}>
            <option value="selected">已选 {selectedPapers.size} 篇</option><option value="all">全部论文</option>
          </select>
        </label> : <span className="text-slate-500">{ready ? `使用当前研究的全部 ${task.papers?.length || 0} 篇论文` : canStart ? '检索完成后将自动开始构思' : '本次检索已中断，请在完成的研究中创建新构思。'}</span>}
        {!conference && ready && !!task.papers?.length && <button className="text-blue-700 hover:underline" onClick={onSelectPapers}>选择核心论文</button>}
        <button className="btn-primary ml-auto" disabled={submitting || !canStart || (conference && !focus.trim())} onClick={() => void start()}>{submitting ? '正在创建…' : conference ? '添加专题' : '新建构思'}</button>
      </div>
      {error && <p role="alert" className="error-banner">{error}</p>}
    </section>
    {listError && <p className="error-banner" role="alert">{listError} <button className="underline" onClick={() => setRevision(n => n + 1)}>刷新作业列表</button></p>}
    {conference && <section className="panel p-5 sm:p-6">
      <h2 className="font-semibold text-slate-900">研究专题</h2>
      {!runs && !listError && <p className="mt-2 text-sm text-slate-500">正在读取专题…</p>}
      {runs && !runs.length && !requestedFocuses.length && <p className="mt-2 text-sm text-slate-500">尚未添加专题。</p>}
      <ul className="mt-3 divide-y divide-slate-100 text-sm">
        {runs?.map(run => <li key={run.id}>
          <button className={`flex w-full flex-wrap justify-between gap-2 rounded px-2 py-3 text-left hover:bg-blue-50 ${activeId === run.id ? 'bg-blue-50 text-blue-800' : 'text-slate-700'}`}
            aria-pressed={activeId === run.id} onClick={() => select(run.id)}>
            <span className="font-medium">{run.focus || run.id}</span><span>{statusLabels[run.status]}</span>
          </button>
        </li>)}
        {requestedFocuses.map(topic => <li className="flex justify-between gap-2 px-2 py-3 text-slate-500" key={topic}>
          <span>{topic}</span><span>{task.status === 'failed' || task.status === 'cancelled' ? '未启动' : ready ? '待启动' : '等待会议趋势'}</span>
        </li>)}
      </ul>
    </section>}
    {!conference && !!runs?.length && <label className="flex flex-wrap items-center gap-3 text-sm font-medium text-slate-700">
      构思记录
      <select className="max-w-full rounded-lg border border-slate-200 bg-white px-3 py-2" value={activeId} onChange={e => select(e.target.value)}>
        {!runs.some(r => r.id === activeId) && <option value={activeId}>{activeId}</option>}
        {runs.map(r => <option key={r.id} value={r.id}>{r.id} · {statusLabels[r.status]}{r.focus ? ' · ' + r.focus : ''}</option>)}
      </select>
    </label>}
    {activeId && <RunDetail key={activeId} taskId={task.id} id={activeId} papers={task.papers} updatedAt={runs?.find(row => row.id === activeId)?.updated_at} reloadList={() => setRevision(n => n + 1)} />}
  </div>
}
