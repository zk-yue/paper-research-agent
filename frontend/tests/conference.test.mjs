import test from 'node:test'
import assert from 'node:assert/strict'
import { conferenceRequest, conferenceVenues, pageOf } from '../src/lib/conference.ts'
import { arxivIdentifier, filterPapers, taskTitle, toggleVisibleSelection } from '../src/lib/research.ts'

test('the catalogue distinguishes arXiv identifiers from proceedings identifiers', () => {
  for (const value of ['openreview:gQFYIM5dJy', 'https://proceedings.mlr.press/v1/example.html', 'https://dblp.org/rec/conf/xyz/a']) {
    assert.equal(arxivIdentifier(value), undefined)
  }
  assert.equal(arxivIdentifier('arXiv:2404.12345v2'), '2404.12345v2')
  assert.equal(arxivIdentifier('cs.LG/0601001'), 'cs.LG/0601001')
})

test('conference submission preserves an exact edition with independent optional topics', () => {
  assert.equal(new Set(conferenceVenues).size, 9)
  assert.deepEqual(conferenceRequest('CoRL', 2026, ' WAM \r\n\nVLA\nwam '), {
    search_mode: 'conference', conference_venue: 'CoRL', conference_year: 2026, conference_focuses: ['WAM', 'VLA'],
  })
  assert.deepEqual(conferenceRequest('RSS', 2025, '').conference_focuses, [])
  assert.equal(taskTitle({ ...conferenceRequest('CoRL', 2026, ''), keywords: [] }), 'CoRL 2026 会议研究')
})

test('theme, query and page selection preserve original indices across a large proceedings list', () => {
  const papers = Array.from({ length: 121 }, (_, i) => ({ title: 'Study ' + i, authors: 'An', conference_paper_id: 'p' + i }))
  const themeIds = papers.filter((_, i) => i % 2 === 0).map(p => p.conference_paper_id)
  const matches = filterPapers(papers, 'study', 'original', themeIds)
  const { page, pages, rows } = pageOf(matches, 99, 50)
  assert.equal(page, 2)
  assert.equal(pages, 2)
  assert.equal(rows.length, 11)
  assert.deepEqual(rows.map(row => row.index), Array.from({ length: 11 }, (_, i) => 100 + 2 * i))
  const previous = new Set([0, 1])
  const selection = toggleVisibleSelection(previous, rows.map(row => row.index))
  assert.deepEqual([...selection], [0, 1, ...rows.map(row => row.index)])
  assert.deepEqual(filterPapers(papers, 'p119', 'original').map(row => row.index), [119])
  assert.deepEqual(pageOf(filterPapers(papers, '', 'original', []), 4, 50), { page: 1, pages: 1, rows: [] })
})
