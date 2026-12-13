import type { PaperInfo, TaskSummary } from '../api/types'

export function arxivIdentifier(value?: string) {
  return /^(?:arxiv:)?(\d{4}\.\d{4,5}(?:v\d+)?|[a-z][a-z.-]*\/\d{7}(?:v\d+)?)$/i.exec(value || '')?.[1]
}

export function taskTitle(task: Pick<TaskSummary, 'topic' | 'keywords' | 'conference_venue' | 'conference_year' | 'search_mode'>) {
  if (task.search_mode === 'conference' && task.conference_venue && task.conference_year) {
    return `${task.conference_venue} ${task.conference_year} 会议研究`
  }
  if (task.search_mode === 'benchmark') {
    const name = task.topic?.trim() || ''
    if (!name || /^https?:\/\//i.test(name) || /^(?:arxiv:)?\d{4}\.\d{4,5}$/i.test(name)) return '基准追踪'
    return `${name} 基准追踪`
  }
  return task.topic?.trim() || task.keywords.join(' · ') || '未命名研究'
}
export function filterTasks(
  tasks: TaskSummary[],
  query: string,
  status: string,
  sort: string,
) {
  const term = query.trim().toLocaleLowerCase()
  return tasks
    .filter((task) => {
      const matchesStatus =
        status === 'all' ||
        (status === 'active'
          ? ['pending', 'running'].includes(task.status)
          : task.status === status)
      return (
        matchesStatus &&
        `${taskTitle(task)} ${task.keywords.join(' ')} ${task.id}`
          .toLocaleLowerCase()
          .includes(term)
      )
    })
    .sort((a, b) =>
      sort === 'papers'
        ? b.paper_count - a.paper_count
        : b.created_at.localeCompare(a.created_at),
    )
}
export function filterPapers(papers: PaperInfo[], query: string, sort: string, conferenceIds?: string[]) {
  const term = query.trim().toLocaleLowerCase()
  const memberIds = conferenceIds ? new Set(conferenceIds) : null
  // Carry the original index through filtering/sorting: API selections use it.
  const rows = papers
    .map((paper, index) => ({ paper, index }))
    .filter(({ paper }) => !memberIds || memberIds.has(paper.conference_paper_id || ''))
    .filter(({ paper }) =>
      `${paper.title} ${paper.authors} ${paper.summary_cn || ''} ${paper.abstract || ''} ${paper.conference_paper_id || ''}`
        .toLocaleLowerCase()
        .includes(term),
    )
  if (sort === 'relevance')
    rows.sort(
      (a, b) =>
        (b.paper.relevance_score ?? -1) - (a.paper.relevance_score ?? -1),
    )
  if (sort === 'year')
    rows.sort(
      (a, b) => (Number(b.paper.year) || 0) - (Number(a.paper.year) || 0),
    )
  return rows
}
export function toggleVisibleSelection(
  selected: Set<number>,
  visible: number[],
): Set<number> {
  const next = new Set(selected)
  const allSelected =
    visible.length > 0 && visible.every((index) => selected.has(index))
  visible.forEach((index) => {
    if (allSelected) next.delete(index)
    else next.add(index)
  })
  return next
}
export function downloadCounts(results: Record<string, { success?: boolean }>) {
  const entries = Object.values(results)
  return {
    total: entries.length,
    success: entries.filter((result) => result.success).length,
    failed: entries.filter((result) => !result.success).length,
  }
}
