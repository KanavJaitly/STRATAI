import { fireEvent, screen, waitFor, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { afterEach, describe, expect, it, vi } from 'vitest'

import type { SpecVersion } from '../api/types'
import { GameSpecPage } from './GameSpecPage'
import { sha256Hex } from '../lib/sha256'
import { WRITE_OFF, WRITE_OK, apiError, mockApi } from '../test/mockApi'
import { renderPage } from '../test/render'

afterEach(() => vi.unstubAllGlobals())

const workflow = (spec_state: string, extra = {}) => ({
  season: 2099, source_uploaded: false, manuals: 0, spec_versions: 0, spec_state, approved_version: null,
  entry_started_at: null, note: 'Uploading the manual validates nothing.', ...extra,
})

const version = (patch: Partial<SpecVersion>): SpecVersion => ({
  id: 7, season: 2099, version: 1, spec_json: { game_name: 'Synthetic' }, complete: false,
  validation_errors: [{ field: 'match_length', message: 'Field required' }], spec_sha256: null, manual_id: null,
  based_on_id: null, status: 'draft', created_by: 'Test Person', created_at: '2099-01-05T12:00:00Z',
  entry_started_at: '2099-01-05T12:00:00Z', submitted_at: null, reviewed_by: null, reviewed_at: null, review_note: null,
  ...patch,
})

const manual = { id: 3, season: 2099, game_name: 'Synthetic', filename: 'manual.pdf', media_type: 'application/pdf',
  byte_size: 2048, content_sha256: 'a'.repeat(64), uploaded_by: 'Test Person', uploaded_at: '2099-01-04T00:00:00Z' }

async function chooseAndUpload(content: string) {
  const user = userEvent.setup()
  await user.upload(await screen.findByLabelText('Manual PDF'), new File([content], 'manual.pdf', { type: 'application/pdf' }))
  await user.type(screen.getByLabelText('Game name'), 'Synthetic')
  await screen.findByText(/This file's sha256/)
  await waitFor(() => expect(screen.getByRole('button', { name: 'Upload manual' })).toBeEnabled())
  await user.click(screen.getByRole('button', { name: 'Upload manual' }))
}

/** The verification state the server derives when no report is stored (data/game_spec_verification.py). */
const unverified = (s: SpecVersion) => (s.status === 'draft' ? 'draft' : s.status)

function base(specs: SpecVersion[] = [], state = 'no_structured_spec', access: object = WRITE_OK) {
  return {
    ...access,
    'GET /human-inputs/seasons/2099/workflow': workflow(state),
    'GET /human-inputs/game-manuals': [],
    'GET /human-inputs/seasons/2099/specs': specs,
    'GET /human-inputs/seasons/2099/spec-verification':
      { versions: specs.map((s) => ({ spec_id: s.id, version: s.version, status: s.status, state: unverified(s) })) },
    ...Object.fromEntries(specs.map((s) => [`GET /human-inputs/specs/${s.id}/verification`,
      { spec_id: s.id, version: s.version, status: s.status, state: unverified(s), manual_id: s.manual_id, report: null }])),
  }
}

const report = (result: 'machine_verified' | 'needs_review', extra = {}) => ({
  verifier: 'gamespec-verify-v1', manual_id: 3, season: 2099, result,
  counts: { verified: 4, discrepancies: result === 'needs_review' ? 1 : 0, missing: 0, ambiguous: 0,
    unsupported_interpretations: 0 },
  verified: [{ item: 'scoring_actions[0].points', spec: 2, source: 2, page: 12 }],
  discrepancies: result === 'needs_review'
    ? [{ item: 'scoring_actions[1].points', spec: 5, source: 4, page: 12,
      correction: { path: ['scoring_actions', 1, 'points'], from: 5, to: 4 } }]
    : [],
  missing: [], ambiguous: [], unsupported_interpretations: [],
  recommended_corrections: [], markers_remaining: false, note: 'n', ...extra,
})

describe('Game manual and spec workflow', () => {
  it('shows the workflow state and that an upload validates nothing', async () => {
    mockApi(base())
    renderPage(<GameSpecPage />)
    expect(await screen.findByText(/Uploading the manual validates nothing/)).toBeInTheDocument()
    expect(screen.getByLabelText('Workflow state')).toHaveTextContent('Source uploaded')
  })

  it('uploads the PDF with its metadata and reports a re-upload as the existing manual, not a replacement', async () => {
    const bytes = '%PDF-1.7 synthetic'
    const sha = await sha256Hex(new TextEncoder().encode(bytes).buffer as ArrayBuffer)
    const mock = mockApi({ ...base(), 'POST /human-inputs/game-manuals':
      { status: 200, body: { manual: { ...manual, content_sha256: sha }, created: false } },
      'POST /human-inputs/game-manuals/3/processing': { status: 202, body: { state: 'succeeded' } } })
    renderPage(<GameSpecPage />)
    await chooseAndUpload(bytes)
    expect(await screen.findByText(/already manual #3. Nothing was replaced or duplicated/)).toBeInTheDocument()
    const upload = mock.writes()[0]
    expect(upload.headers['Content-Type']).toBe('application/pdf')
    expect(upload.query.get('uploaded_by')).toBe('Test Person')
    expect(upload.query.get('season')).toBe('2099')
  })

  it('checks the file before upload and starts processing after it, as the Game manual page does', async () => {
    const user = userEvent.setup()
    const mock = mockApi({ ...base(), 'POST /human-inputs/game-manuals': { status: 201, body: { manual, created: true } } })
    renderPage(<GameSpecPage />)
    await user.upload(await screen.findByLabelText('Manual PDF'), new File(['not a pdf'], 'manual.pdf', { type: 'application/pdf' }))
    await user.type(screen.getByLabelText('Game name'), 'Synthetic')
    expect(await screen.findByRole('alert')).toHaveTextContent(/not a PDF/)
    expect(screen.getByRole('button', { name: 'Upload manual' })).toBeDisabled()
    expect(mock.writes()).toHaveLength(0)
  })

  it("refuses to report success when the server's checksum differs from the file's", async () => {
    mockApi({ ...base(), 'POST /human-inputs/game-manuals': { status: 201, body: { manual, created: true } } })
    renderPage(<GameSpecPage />)
    await chooseAndUpload('%PDF-1.7 synthetic')
    expect(await screen.findByRole('alert')).toHaveTextContent(/does not match this file's/)
    expect(screen.queryByText(/Stored as manual/)).not.toBeInTheDocument()
  })

  it('saves a blank-started draft as a new version without inventing any rules', async () => {
    const saved = version({})
    const mock = mockApi({ ...base(), 'POST /human-inputs/seasons/2099/specs': { status: 201, body: saved } })
    renderPage(<GameSpecPage />)
    const user = userEvent.setup()
    await user.click(await screen.findByRole('button', { name: 'New blank version' }))
    await user.type(screen.getByLabelText('Spec game name'), 'Synthetic')
    await user.click(screen.getByRole('button', { name: 'Save as new version' }))
    await screen.findByText('Saved as a new version.')
    const body = mock.writes()[0].body as { spec_json: Record<string, unknown>; created_by: string; based_on_id: null }
    expect(body.created_by).toBe('Test Person')
    expect(body.based_on_id).toBeNull()
    expect(body.spec_json).toEqual({ game_name: 'Synthetic', match_length: {}, scoring_actions: [], ranking_point_rules: [],
      field_elements: [], source: {} })
  })

  it('keeps an incomplete draft out of review and lists what is missing', async () => {
    mockApi(base([version({})], 'structured_spec_incomplete'))
    renderPage(<GameSpecPage />)
    await userEvent.click(await screen.findByRole('button', { name: 'view' }))
    const detail = screen.getByTestId('spec-detail')
    expect(within(detail).getByText(/Still incomplete/)).toBeInTheDocument()
    expect(within(detail).getByText('match_length')).toBeInTheDocument()
    expect(within(detail).getByRole('button', { name: 'Submit for human review' })).toBeDisabled()
  })

  it('needs a note to return a spec, and records the named reviewer on approval', async () => {
    const awaiting = version({ status: 'awaiting_review', complete: true, validation_errors: [], spec_sha256: 'b'.repeat(64) })
    const mock = mockApi({
      ...base([awaiting], 'awaiting_human_review'),
      'POST /human-inputs/specs/7/review': { ...awaiting, status: 'approved', reviewed_by: 'Test Person' },
    })
    renderPage(<GameSpecPage />)
    await userEvent.click(await screen.findByRole('button', { name: 'view' }))
    expect(screen.getByRole('button', { name: 'Return for changes' })).toBeDisabled()
    fireEvent.change(screen.getByLabelText('Review note'), { target: { value: 'checked against §6' } })
    await userEvent.click(screen.getByRole('button', { name: 'Approve' }))
    await screen.findByText('Approved.')
    expect(mock.writes()[0].body).toEqual({ reviewer: 'Test Person', approve: true, note: 'checked against §6' })
  })

  it('shows the server refusing a state change', async () => {
    const draft = version({ complete: true, validation_errors: [] })
    mockApi({ ...base([draft], 'draft_complete_not_submitted'),
      'POST /human-inputs/specs/7/submit': apiError(409, 'invalid_state', 'spec 7 is approved, not draft') })
    renderPage(<GameSpecPage />)
    await userEvent.click(await screen.findByRole('button', { name: 'view' }))
    await userEvent.click(screen.getByRole('button', { name: 'Submit for human review' }))
    expect(await screen.findByRole('alert')).toHaveTextContent('invalid_state')
  })

  it('labels every version with its verification state, and machine-verified as not approved', async () => {
    const linked = version({ manual_id: 3, complete: true, validation_errors: [], spec_sha256: 'c'.repeat(64) })
    mockApi({ ...base([linked], 'draft_complete_not_submitted'),
      'GET /human-inputs/seasons/2099/spec-verification':
        { versions: [{ spec_id: 7, version: 1, status: 'draft', state: 'machine_verified' }] },
      'GET /human-inputs/specs/7/verification': { spec_id: 7, version: 1, status: 'draft', state: 'machine_verified',
        manual_id: 3, report: report('machine_verified') } })
    renderPage(<GameSpecPage />)
    expect(await screen.findByText('machine-verified (not approved)')).toBeInTheDocument()
    await userEvent.click(screen.getByRole('button', { name: 'view' }))
    const panel = await screen.findByLabelText('Automated verification')
    expect(within(panel).getByText(/Machine-verified is not approved/)).toBeInTheDocument()
    expect(await within(panel).findByText(/Verified 4/)).toBeInTheDocument()
  })

  it('runs verification as the named actor, shows the discrepancy with its page, and reloads on a corrected draft', async () => {
    const linked = version({ manual_id: 3, complete: true, validation_errors: [], spec_sha256: 'c'.repeat(64) })
    let ran = false
    const mock = mockApi({ ...base([linked], 'draft_complete_not_submitted'),
      'GET /human-inputs/specs/7/verification': () => ({ spec_id: 7, version: 1, status: 'draft',
        state: ran ? 'needs_review' : 'draft', manual_id: 3, report: ran ? report('needs_review') : null }),
      'POST /human-inputs/specs/7/verification': () => {
        ran = true
        return { spec_id: 7, state: 'needs_review', report: report('needs_review'),
          corrected_spec: { id: 8, version: 2, state: 'draft' } }
      } })
    renderPage(<GameSpecPage />)
    await userEvent.click(await screen.findByRole('button', { name: 'view' }))
    const panel = await screen.findByLabelText('Automated verification')
    await userEvent.click(within(panel).getByLabelText(/save unambiguous corrections/))
    await userEvent.click(within(panel).getByRole('button', { name: 'Verify against the manual' }))
    expect(await within(panel).findByText('Verification recorded.')).toBeInTheDocument()
    expect(mock.writes()[0].body).toEqual({ requested_by: 'Test Person', apply_corrections: true })
    // the versions table's Verification column is reloaded after every run, not only when a draft was created
    await waitFor(() => expect(mock.calls.filter((c) => c.path === '/human-inputs/seasons/2099/spec-verification')
      .length).toBeGreaterThanOrEqual(2))
    const discrepancy = (await within(panel).findByText(/proposed correction: 4/)).closest('li') as HTMLElement
    expect(discrepancy).toHaveTextContent('scoring_actions[1].points · spec 5 · manual 4')
    expect(within(discrepancy).getByRole('link', { name: 'p. 12' }))
      .toHaveAttribute('href', expect.stringMatching(/\/game-manuals\/3\/file#page=12$/))
  })

  it('says an unlinked version cannot be verified and offers no run button', async () => {
    mockApi(base([version({})], 'structured_spec_incomplete'))
    renderPage(<GameSpecPage />)
    await userEvent.click(await screen.findByRole('button', { name: 'view' }))
    const panel = await screen.findByLabelText('Automated verification')
    expect(within(panel).getByText(/not linked to a manual, so it cannot be verified/)).toBeInTheDocument()
    expect(within(panel).queryByRole('button', { name: 'Verify against the manual' })).not.toBeInTheDocument()
  })

  it('offers no write controls when the server has writes disabled', async () => {
    mockApi(base([], 'no_structured_spec', WRITE_OFF))
    renderPage(<GameSpecPage />)
    expect((await screen.findAllByText(/Writes are disabled on this server/)).length).toBeGreaterThan(0)
    expect(screen.queryByLabelText('Manual PDF')).not.toBeInTheDocument()
    expect(screen.queryByRole('button', { name: 'New blank version' })).not.toBeInTheDocument()
  })
})
