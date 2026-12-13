import type { CreateConferenceTask } from '../api/types'

export const conferenceVenues = ['CoRL', 'RSS', 'ICRA', 'IROS', 'CVPR', 'ICCV', 'ICML', 'ICLR', 'NeurIPS'] as const

export function conferenceRequest(venue: string, year: number, topics: string): CreateConferenceTask {
  const unique = new Map<string, string>()
  for (const line of topics.split(/\r?\n/)) {
    const focus = line.trim().replace(/\s+/g, ' ')
    const key = focus.toLowerCase()
    if (focus && !unique.has(key)) unique.set(key, focus)
  }
  return {
    search_mode: 'conference',
    conference_venue: venue,
    conference_year: year,
    conference_focuses: [...unique.values()],
  }
}

export function pageOf<T>(rows: T[], requestedPage: number, size: number) {
  const pages = Math.max(1, Math.ceil(rows.length / size))
  const page = Math.min(Math.max(1, requestedPage), pages)
  const start = (page - 1) * size
  return { page, pages, rows: rows.slice(start, start + size) }
}
