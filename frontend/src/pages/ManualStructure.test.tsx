// Game manual structure, search and revisions (2026-11-28). SYNTHETIC fixture data through a mocked API: an invented
// season (2099), invented rules and invented values. Nothing here is a game manual.
import { screen, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { afterEach, describe, expect, it } from 'vitest'

import { setWriteToken } from '../api/client'
import type { SeasonDocument } from '../api/managerTypes'
import { WRITE_OK, apiError, mockApi } from '../test/mockApi'
import { renderPage } from '../test/render'
import { ManualSearch, RevisionCompare, StructurePanel } from './ManualStructure'

const MANUAL = { id: 7, season: 2099, game_name: 'SYNTHETICA', filename: 'manual.pdf', media_type: 'application/pdf',
  byte_size: 2048, content_sha256: 'a'.repeat(64), uploaded_by: 'Test Person', uploaded_at: '2099-01-06T12:00:00Z' }
const SUMMARY = {
  stage_version: 'manual-struct-v1', manual_sha256: 'a'.repeat(64), season: 2099,
  document: { version: 'TU03', version_votes: { TU03: 6 }, version_note: null, section_versions: {},
    document_type: 'game_manual', season: 2099, title_line: 'Game Manual' },
  rule_families: { G: 2 }, rules: 2, conflicts: 1,
  scoring_tables: [{ table: '6-1', caption: 'Table 6-1 SYNTHETICA point values', page: 7, columns: ['AUTO', 'TELEOP'],
    flags: ['rows_need_review'], rows: 2 }],
  checks: [{ code: 'table_rows_need_review', table: '6-1', page: 7, rows: ['HOVER above PAD'] }],
  ocr: { image_only_pages: [], status: 'not_needed' }, authoritative: false, status: 'machine_extracted_unverified',
  note: 'unverified',
  conflict_list: [{ kind: 'undefined_reference', rule_id: 'G102', reference: 'G999', page: 2, note: 'a reference …' }],
  rule_check: { rules: 2, verified: 1, problems: [{ rule_id: 'G102', problem: 'undefined_reference', page: 2 }] },
}
const RULES = { count: 2, rules: [
  { rule_id: 'G101', family: 'G', title: 'Stay safe.', page: 2, pages: [2], section: { number: '7.1', title: 'Safety' },
    penalty_terms: ['MINOR FOUL'], periods: ['AUTO'], references: [], referenced_by: ['G102'], flags: [], confidence: 'high' },
  { rule_id: 'G102', family: 'G', title: 'Score fairly.', page: 2, pages: [2], section: { number: '7.1', title: 'Safety' },
    penalty_terms: ['MAJOR FOUL'], periods: [], references: ['G101', 'G999'], referenced_by: [], flags: [],
    confidence: 'high' },
] }
const G101 = { ...RULES.rules[0], marked: true, text: 'ROBOTS may not leave the FIELD unless a REFEREE allows it.',
  violation: 'MINOR FOUL.', notes: null, top_section: { number: '7', title: 'Game Rules' },
  modality: { prohibition: true, requirement: false, permission: false }, exceptions: ['unless a REFEREE allows it'],
  conditions: [], terms: [], section_references: [], status: 'machine_extracted_unverified', manual_id: 7,
  season: 2099, document_version: 'TU03' }
const TABLES = { tables: [{ table: '6-1', caption: 'Table 6-1 SYNTHETICA point values', page: 7,
  columns: ['AUTO', 'TELEOP'], flags: ['rows_need_review', 'text_cells_need_review'],
  status: 'machine_extracted_unverified', method: 'pdf_text_positions', note: 'values placed by the PDF text positions',
  text_cells: [{ page: 8, text: 'The WIN threshold is reduced to 5 WIDGETS for both ALLIANCES', flags: ['text_only_cell'],
    status: 'machine_extracted_unverified' }],
  rows: [
    { group: null, label: 'WIDGET scored low', values: { AUTO: 2, TELEOP: 1 }, unassigned_values: [], flags: [],
      conditions: [], marked: false, confidence: 'high', page: 7, status: 'machine_extracted_unverified' },
    { group: null, label: 'HOVER above PAD', values: {}, unassigned_values: ['7'], flags: ['column_ambiguous'],
      conditions: [], marked: false, confidence: 'low', page: 7, status: 'machine_extracted_unverified' },
  ] }] }

const CITATION = { manual_id: 7, season: 2099, game_name: 'SYNTHETICA', filename: 'manual.pdf', content_sha256: 'a'.repeat(64),
  document_version: 'TU03', revision_status: 'historical_revision', page: 2, section: { number: '7.1', title: 'Safety' },
  rule_id: 'G101' }

afterEach(() => setWriteToken(''))

describe('StructurePanel', () => {
  it('lists the rules, opens one with its citation, and shows a flagged table row as flagged', async () => {
    mockApi({ ...WRITE_OK, 'GET /human-inputs/game-manuals/7/structure': SUMMARY,
      'GET /human-inputs/game-manuals/7/rules': RULES, 'GET /human-inputs/game-manuals/7/rules/G101': G101,
      'GET /human-inputs/game-manuals/7/scoring-tables': TABLES })
    renderPage(<StructurePanel manual={MANUAL} />)
    const user = userEvent.setup()
    expect(await screen.findByText(/A computer read these from the manual/)).toBeInTheDocument()
    expect(screen.getByText('TU03')).toBeInTheDocument()
    await user.click(await screen.findByRole('button', { name: 'G101' }))
    const card = await screen.findByRole('article', { name: 'Rule G101' })
    expect(within(card).getByText(/may not leave the FIELD/)).toBeInTheDocument()
    expect(within(card).getByRole('link', { name: 'p. 2' })).toHaveAttribute('href', expect.stringMatching(/file#page=2$/))
    expect(within(card).getByText(/prohibition/)).toBeInTheDocument()
    await user.click(screen.getByRole('tab', { name: /Scoring tables/ }))
    const flagged = (await screen.findByText('HOVER above PAD')).closest('tr')!
    expect(flagged).toHaveClass('flagged')
    expect(within(flagged).getByText(/column_ambiguous, unplaced: 7/)).toBeInTheDocument()
    const cells = screen.getByLabelText(/Text cells of Table 6-1/)
    expect(cells).toHaveTextContent(/not values, but one can change a value or a threshold/)
    expect(within(cells).getByRole('link', { name: 'p. 8' })).toHaveAttribute('href', expect.stringMatching(/#page=8$/))
    expect(cells).toHaveTextContent('reduced to 5 WIDGETS')
    await user.click(screen.getByRole('tab', { name: /Things to check/ }))
    expect(await screen.findByText(/G102 → G999/)).toBeInTheDocument()
    expect(screen.getByText(/Rules re-checked against the raw page text/)).toHaveTextContent(
      /1 of 2.*G102 \(undefined_reference\)/)
  })

  it('offers to structure a processed manual that has no structure yet, behind the write token', async () => {
    let structured = false
    const api = mockApi({ ...WRITE_OK,
      'GET /human-inputs/game-manuals/7/structure': () => (structured ? SUMMARY
        : apiError(409, 'not_structured', 'the manual has not been structured yet')),
      'POST /human-inputs/game-manuals/7/structure': () => { structured = true; return SUMMARY },
      'GET /human-inputs/game-manuals/7/rules': RULES })
    setWriteToken('token')
    renderPage(<StructurePanel manual={MANUAL} />)
    const user = userEvent.setup()
    await user.click(await screen.findByRole('button', { name: 'Structure now' }))
    expect(await screen.findByText(/A computer read these from the manual/)).toBeInTheDocument()
    expect(api.writes().map((c) => c.path)).toEqual(['/human-inputs/game-manuals/7/structure'])
  })
})

describe('StructurePanel while structuring', () => {
  it('says the manual is being structured and polls until it is', async () => {
    let calls = 0
    mockApi({ 'GET /human-inputs/game-manuals/7/structure': () => (++calls < 2
      ? apiError(409, 'structuring', 'the manual is being structured now') : SUMMARY),
    'GET /human-inputs/game-manuals/7/rules': RULES })
    renderPage(<StructurePanel manual={MANUAL} />)
    expect(await screen.findByText(/Structuring the manual/)).toBeInTheDocument()
    expect(await screen.findByText(/A computer read these from the manual/, {}, { timeout: 4000 })).toBeInTheDocument()
    expect(screen.queryByRole('button', { name: 'Structure now' })).not.toBeInTheDocument()
  })

  it('explains a file processed as another season and offers nothing to run', async () => {
    mockApi({ 'GET /human-inputs/game-manuals/7/structure': apiError(409, 'wrong_season',
      'this file was processed as the 2098 manual, not 2099') })
    renderPage(<StructurePanel manual={MANUAL} />)
    expect(await screen.findByText(/processed as the 2098 manual/)).toBeInTheDocument()
    expect(screen.queryByRole('button', { name: 'Structure now' })).not.toBeInTheDocument()
  })
})

describe('ManualSearch', () => {
  it('shows cited results and labels an earlier revision as historical', async () => {
    const api = mockApi({ 'GET /human-inputs/seasons/2099/manual-search': {
      season: 2099, query: 'g101', answer_status: 'found', note: 'Evidence only.', searched: [],
      newer_uploads_not_current: [{ manual_id: 9, filename: 'rev3.pdf', processing_status: 'running', structured: false,
        document_type: null }],
      results: [{ kind: 'rule', score: null, evidence_type: 'rule_text', citation: CITATION, passage: 'Stay safe.',
        rule_id: 'G101', title: 'Stay safe.', violation: 'MINOR FOUL.', conflicted: true,
        other_definition_pages: [5], flags: ['multiple_definitions'], confidence: 'low',
        interpretation: { evidence_type: 'machine_interpretation_unverified', penalty_terms: ['MINOR FOUL'],
          periods: [], references: [], referenced_by: [] } }] } })
    renderPage(<ManualSearch season={2099} />)
    const user = userEvent.setup()
    await user.type(screen.getByLabelText('Search the manual'), 'g101')
    await user.click(screen.getByRole('checkbox', { name: /earlier revisions/ }))
    await user.click(screen.getByRole('button', { name: 'Search 2099' }))
    expect(await screen.findByText('historical revision')).toBeInTheDocument()
    expect(screen.getByRole('link', { name: 'p. 2' })).toHaveAttribute('href', expect.stringMatching(/#page=2$/))
    expect(screen.getByText(/version TU03/)).toBeInTheDocument()
    expect(screen.getByText(/A later upload is not the searched revision yet: #9 rev3.pdf/)).toBeInTheDocument()
    expect(screen.getByText(/defined more than once with different text \(also on p. 5\)/)).toBeInTheDocument()
    const call = api.calls.find((c) => c.path === '/human-inputs/seasons/2099/manual-search')!
    expect(call.query.get('q')).toBe('g101')
    expect(call.query.get('include_history')).toBe('true')
  })

  it.each([
    ['insufficient_evidence', /does not support an answer/],
    ['no_structured_manual', /No structured 2099 manual exists yet/],
  ])('says so plainly when the answer is %s', async (status, message) => {
    mockApi({ 'GET /human-inputs/seasons/2099/manual-search': { season: 2099, query: 'x', answer_status: status,
      note: '', searched: [], results: [], newer_uploads_not_current: [] } })
    renderPage(<ManualSearch season={2099} />)
    const user = userEvent.setup()
    await user.type(screen.getByLabelText('Search the manual'), 'x')
    await user.click(screen.getByRole('button', { name: 'Search 2099' }))
    expect(await screen.findByText(message)).toBeInTheDocument()
  })
})

describe('ManualSearch coverage', () => {
  it('names the pages it could not search, even when the answer is that there is no evidence', async () => {
    mockApi({ 'GET /human-inputs/seasons/2099/manual-search': { season: 2099, query: 'hover', note: '', searched: [],
      answer_status: 'insufficient_evidence', results: [], newer_uploads_not_current: [],
      coverage: { fully_searchable: false, note: 'Some pages could not be read and were not searched: an answer may be '
        + 'on them. Text inside figures is not searched.',
      unsearchable_pages: [{ manual_id: 7, filename: 'manual.pdf', pages: [8], ocr_status: 'ocr_unavailable' }] } } })
    renderPage(<ManualSearch season={2099} />)
    const user = userEvent.setup()
    await user.type(screen.getByLabelText('Search the manual'), 'hover')
    await user.click(screen.getByRole('button', { name: 'Search 2099' }))
    const notice = await screen.findByLabelText('Search coverage')
    expect(notice).toHaveTextContent('Not every page was searched: manual.pdf pages 8 (image-only, no OCR engine installed)')
    expect(notice).toHaveTextContent(/an answer may be on them/)
  })

  it('labels a passage read by OCR as unverified OCR text', async () => {
    mockApi({ 'GET /human-inputs/seasons/2099/manual-search': { season: 2099, query: 'hover', note: '', searched: [],
      answer_status: 'found', newer_uploads_not_current: [],
      coverage: { fully_searchable: true, unsearchable_pages: [], note: 'Text inside figures is not searched.' },
      results: [{ kind: 'passage', score: 1.2, evidence_type: 'ocr_text_unverified',
        citation: { ...CITATION, rule_id: null, section: null, page: 8 }, passage: 'A HOVER above the PAD.' }] } })
    renderPage(<ManualSearch season={2099} />)
    const user = userEvent.setup()
    await user.type(screen.getByLabelText('Search the manual'), 'hover')
    await user.click(screen.getByRole('button', { name: 'Search 2099' }))
    expect(await screen.findByText('OCR text (unverified)')).toBeInTheDocument()
    expect(screen.queryByLabelText('Search coverage')).not.toBeInTheDocument()
    expect(screen.getByText('Text inside figures is not searched.')).toBeInTheDocument()
  })
})

describe('RevisionCompare', () => {
  const doc = (id: number, version: string, status: SeasonDocument['revision_status']): SeasonDocument => ({
    manual_id: id, season: 2099, game_name: 'SYNTHETICA', filename: `rev${id}.pdf`, content_sha256: 'a'.repeat(64),
    uploaded_at: '2099-01-06T12:00:00Z', uploaded_by: 'x', processing_status: 'succeeded', structured: true,
    document_type: 'game_manual', version, section_versions: {}, rules: 4, scoring_tables: 1, conflicts: 0,
    revision_status: status, newer_uploads_not_current: [] })

  it('compares two revisions and warns when specs drafted from the earlier one need review', async () => {
    mockApi({ 'GET /human-inputs/game-manuals/1/compare/2': {
      old: { manual_id: 1, season: 2099, version: 'TU03' }, new: { manual_id: 2, season: 2099, version: 'TU04' },
      same_season: true,
      rules: { added: [], removed: [], changed: [{ rule_id: 'G102', fields: ['text'], similarity: 0.8,
        old: { page: 2, title: 'a' }, new: { page: 2, title: 'b' }, diff: [] }] },
      scoring_rows: { added: [], removed: [], changed: [{ table: '6-1', row: 'WIDGET scored high',
        old_values: { AUTO: 5 }, new_values: { AUTO: 6 } }] },
      specs_from_old_document: [{ spec_id: 3, version: 1, status: 'draft' }], review_needed: true, note: 'machine' } })
    renderPage(<RevisionCompare documents={[doc(2, 'TU04', 'current'), doc(1, 'TU03', 'historical_revision')]} />)
    const user = userEvent.setup()
    await user.click(screen.getByRole('button', { name: 'Compare' }))
    expect(await screen.findByText(/may need review: v1 \(draft\)/)).toBeInTheDocument()
    expect(screen.getByText('G102')).toBeInTheDocument()
    expect(screen.getByText('WIDGET scored high')).toBeInTheDocument()
  })
})
