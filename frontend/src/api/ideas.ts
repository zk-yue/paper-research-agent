import { request } from './request'

export type IdeaStatus = 'queued' | 'waiting' | 'running' | 'done' | 'failed' | 'cancelled' | 'interrupted'
export type CandidateAction = 'deepen' | 'extend'

export interface IdeaSummary {
  id: string
  status: IdeaStatus
  stage: string
  message: string
  created_at?: string
  updated_at?: string
  focus?: string
}

export interface IdeaCitation {
  source_id?: string
  title?: string
  url?: string
  section?: string
  level?: string
  page?: number
  quote?: string
  comparison?: string
}

export interface IdeaCandidate {
  id: string
  title: string
  verdict?: 'shortlisted' | 'uncertain' | 'rejected'
  claim?: string
  mechanism?: string
  baseline?: string
  experiment?: string
  metrics?: string
  resources?: string
  rationale?: string
  counterargument?: string
  significance?: string
  objections?: string[]
  evidence_deficits?: string[]
  venue_matches?: Array<{
    id: string; name?: string; scope_url?: string; reason?: string
    paper?: { title: string; url?: string; year?: number }
  }>
  query_budget?: {
    round: number; per_round: Record<string, { queries_used: number; queries_remaining: number; finished: boolean }>
  }
  priority?: number
  selection_note?: string
  next_queries?: string[]
  closest_work?: IdeaCitation[]
  derivation?: string
  inspiration?: IdeaCitation[]
}

export interface IdeaQuery {
  candidate_id?: string
  round?: number
  query: string
  checked_at?: string
  cached?: boolean
  source_ids?: string[]
  diagnostics?: Array<{ source?: string; variant?: string; status?: string; count?: number; error?: string; truncated?: boolean; pages_fetched?: number; page?: number }>
}

export interface IdeaRun extends IdeaSummary {
  conference_report?: {
    markdown: string
    focus: string
    matched_paper_ids?: string[]
    conference_paper_ids: string[]
  }
  candidates?: IdeaCandidate[]
  error?: string
  proposal?: { markdown?: string; candidate_id?: string } | null
  previous_proposals?: Array<{ candidate_id: string; operation_id: string; proposal?: { markdown?: string } }>
  evidence?: Array<{
    id: string; title: string; url?: string; level?: string
    passages?: Array<{ id?: string; text?: string; section?: string; page?: number; level?: string }>
  }>
  research?: {
    map?: Array<IdeaCitation & { map_id?: string; problem?: string; method?: string; evaluation?: string; conditions?: string; finding?: string; failure?: string; limitation?: string }>
    synthesis?: { mapped_rows: number; themes: Array<{ id: string; problem?: string; method?: string; conditions?: string; finding?: string; failure?: string; conflict?: string; map_ids: string[]; anchor_ids: string[] }> }
    queries?: IdeaQuery[]
    map_coverage?: { selected: number; available: number; mapped: number; missing: number; metadata_only: number }
    screening_batches?: Record<string, { total: number; screened: number; batch_size: number }>
    references?: {source_ids?: string[]; diagnostics?: IdeaQuery['diagnostics']}
    nearest_references?: Record<string, { seed_ids: string[]; retained?: string[]; diagnostics?: IdeaQuery['diagnostics'] }>
    gaps?: string[]
  }
  budget?: { rounds?: number; queries_per_round?: number }
  venues?: {
    catalog?: { version?: string; url?: string }
    venues?: Array<{
      id: string; name?: string; category?: string; scope?: string; scope_url?: string
      papers?: Array<{ title: string; url?: string; year?: number }>
    }>
    gaps?: string[]
  }
}

const collection = (task: string) => '/tasks/' + encodeURIComponent(task) + '/ideas'
const run = (task: string, id: string) => collection(task) + '/' + encodeURIComponent(id)

export const createIdea = (task: string, indices?: number[], focus = '') =>
  request<{idea_id: string}>(collection(task), { method: 'POST', body: { paper_indices: indices, focus } })
export const listIdeas = (task: string, signal?: AbortSignal) => request<IdeaSummary[]>(collection(task), { signal })
export const getIdea = (task: string, id: string, signal?: AbortSignal) => request<IdeaRun>(run(task, id), { signal })
export const changeIdea = (task: string, id: string, action: CandidateAction | 'resume' | 'cancel', candidate?: string) =>
  request(run(task, id) + '/' + action, { method: 'POST', body: candidate ? { candidate_id: candidate } : undefined })
export const ideaExportUrl = (task: string, id: string) => '/api' + run(task, id) + '/export'
