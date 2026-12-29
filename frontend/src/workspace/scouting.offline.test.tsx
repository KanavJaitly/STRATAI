// The team's own scouting questions, reports that wait for a connection, pit scouting, the team's notes and the match
// board (2026-12-29). Synthetic data only.

import 'fake-indexeddb/auto'
import { render, screen, waitFor, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { MemoryRouter } from 'react-router-dom'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'

import type { SessionInfo } from '../auth/api'
import { noteAnswer, forgetSavedCopies } from '../api/savedCopies'
import { SavedCopyNotice } from '../components/SavedCopyNotice'
import { ADMIN_SESSION, BASE_SESSION, SignedInAs } from '../test/auth'
import { BLUE, EVENT, MATCH, MATCHES, RED, RECOMMEND, WIN_PROBABILITY } from '../test/dashboardFixtures'
import { apiError, mockApi } from '../test/mockApi'
import { clearSeasonEvents } from './events'
import { untilText } from './eventData'
import { MatchBoardPage } from './MatchBoardPage'
import { discard, sendWaiting, waiting } from './outbox'
import { missingAnswer, toAnswers } from './answers'
import { ScoutingFormTab } from './ScoutingFormEditor'
import { ScoutingDashboardPage } from './ScoutingPage'
import { MatchNotebook } from './TeamNotebook'

vi.mock('./photo', () => ({ smallPhoto: async () => 'cGhvdG8=' }))

const USER = ADMIN_SESSION.user!.id
const MATCH_FORM = { form_id: 7, questions: [
  { id: 'scored', label: 'Pieces scored', type: 'number', required: false },
  { id: 'climb', label: 'Climbed', type: 'yes_no', required: true },
  { id: 'start', label: 'Start', type: 'choice', required: false, options: ['Left', 'Right'] }] }
const PIT_FORM = { form_id: null, questions: [{ id: 'drivetrain', label: 'Drivetrain', type: 'choice', required: false, options: ['Swerve', 'Tank'] }] }
const FORMS = { match: MATCH_FORM, pit: PIT_FORM }
const TEAM_EVENTS = { team_events: [{ event_key: EVENT, name: 'Synthetic Regional', start_date: '2099-03-01', end_date: '2099-03-03', status: 'current' }],
  pinned_event_key: null, current_event_key: EVENT, current_reason: 'now', scouting_instructions: null }
const ROSTER = { event_key: EVENT, teams: [...RED, ...BLUE].map((team_number) => ({ team_number, name: null })) }
const profile = (defense: number | null, count: number) => ({ defense_score: defense, defense_observation_count: count,
  defense_agreement: defense === null ? null : 0.9, defense_insufficient_data: defense === null, feeding_score: null,
  feeding_observation_count: 0, feeding_agreement: null, feeding_insufficient_data: true })
const notes = (team: number, over: object = {}) => ({ team_number: team, reports: 0, scouts: 0, profile: profile(null, 0),
  answers: [], notes: [], pit: null, photos: [], ...over })

const base = (): Record<string, unknown> => ({ 'GET /workspace/team-events': TEAM_EVENTS, 'GET /workspace/scouting/forms': FORMS,
  'GET /workspace/scouting/assignments': [], 'GET /workspace/scouting/reports': [], [`GET /events/${EVENT}/matches`]: MATCHES,
  [`GET /events/${EVENT}/teams`]: ROSTER, 'GET /workspace/scouting/pits': { event_key: EVENT, teams: [{ team_number: RED[1], reports: 1, photos: 0 }] },
  'POST /workspace/scouting/reports': { status: 201, body: {} }, 'POST /workspace/scouting/pits': { status: 201, body: {} },
  'POST /workspace/scouting/photos': { status: 201, body: {} } })

function show(page: React.ReactNode, url = '/scouting', session: SessionInfo = ADMIN_SESSION) {
  return render(<SignedInAs session={session}><MemoryRouter initialEntries={[url]}>{page}</MemoryRouter></SignedInAs>)
}

beforeEach(() => window.localStorage.clear())
afterEach(async () => {
  vi.unstubAllGlobals()
  vi.restoreAllMocks()
  clearSeasonEvents()
  for (const entry of await waiting(USER)) await discard(entry.id)
})

async function fillMatchReport() {
  const form = within(await screen.findByRole('form', { name: 'Scouting report' }))
  await waitFor(() => expect(form.getByLabelText('Match').querySelectorAll('option').length).toBeGreaterThan(1))
  await userEvent.selectOptions(form.getByLabelText('Match'), MATCH)
  await userEvent.selectOptions(form.getByLabelText('Team'), String(RED[0]))
  await userEvent.click(form.getByRole('button', { name: 'One more: Pieces scored' }))
  await userEvent.click(form.getByRole('button', { name: 'One more: Pieces scored' }))
  return form
}

describe('the match form', () => {
  it("asks the team's own questions, holds back until a required one is answered, and sends typed answers", async () => {
    const api = mockApi(base())
    show(<ScoutingDashboardPage />)
    const form = await fillMatchReport()
    expect(form.getByRole('button', { name: 'Submit report' })).toBeDisabled()
    expect(form.getByText('“Climbed” needs an answer.')).toBeInTheDocument()
    await userEvent.selectOptions(form.getByLabelText('Climbed (required)'), 'no')
    await userEvent.click(form.getByRole('button', { name: 'Submit report' }))
    expect(await screen.findByText('Report submitted. Thank you!')).toBeInTheDocument()
    const [sent] = api.writes()
    expect(sent.body).toMatchObject({ match_key: MATCH, team_number: RED[0], form_id: 7, answers: { scored: 2, climb: false },
      defense_rating: null, feeding_rating: null })
    expect((sent.body as { client_id: string }).client_id).toMatch(/^[0-9a-f-]{36}$/)
    expect(await waiting(USER)).toEqual([])
  })

  it('keeps a report on the phone without a connection, says so, and sends the same report later', async () => {
    const routes = base()
    routes['POST /workspace/scouting/reports'] = () => { throw new TypeError('Failed to fetch') }
    const api = mockApi(routes)
    show(<ScoutingDashboardPage />)
    const form = await fillMatchReport()
    await userEvent.selectOptions(form.getByLabelText('Climbed (required)'), 'yes')
    await userEvent.click(form.getByRole('button', { name: 'Submit report' }))
    expect(await screen.findByText(/Saved on this phone\. It sends itself/)).toBeInTheDocument()
    expect(await screen.findByText(/1 entry waits for a connection/)).toBeInTheDocument()
    expect(form.getByLabelText('Match')).toHaveValue('') // ready for the next robot
    routes['POST /workspace/scouting/reports'] = { status: 201, body: {} }
    window.dispatchEvent(new Event('online'))
    await waitFor(() => expect(screen.queryByText('On this phone, not sent yet')).toBeNull())
    const ids = api.writes().map((c) => (c.body as { client_id: string }).client_id)
    expect(ids.length).toBeGreaterThan(1)
    expect(new Set(ids).size).toBe(1) // one id for every try, so the server stores it once
  })

  it('keeps the form and explains when the server refuses a report', async () => {
    mockApi({ ...base(), 'POST /workspace/scouting/reports': apiError(422, 'invalid_input', 'Team 1 does not play.') })
    show(<ScoutingDashboardPage />)
    const form = await fillMatchReport()
    await userEvent.selectOptions(form.getByLabelText('Climbed (required)'), 'yes')
    await userEvent.click(form.getByRole('button', { name: 'Submit report' }))
    expect(await form.findByText(/Team 1 does not play/)).toBeInTheDocument()
    expect(form.getByLabelText('Match')).toHaveValue(MATCH)
    expect(await waiting(USER)).toEqual([]) // the form still has it: not kept twice
  })

  it('never sends one member’s waiting reports as another', async () => {
    const routes = base()
    routes['POST /workspace/scouting/pits'] = () => { throw new TypeError('Failed to fetch') }
    const api = mockApi(routes)
    const { submit } = await import('./outbox')
    await submit({ kind: 'pit', userId: USER, eventKey: EVENT, label: 'team 1', body: { event_key: EVENT, team_number: 1,
      form_id: null, answers: {}, notes: 'x' } })
    const tries = api.writes().length
    await sendWaiting(USER + 1)
    expect(api.writes()).toHaveLength(tries)
    expect(await waiting(USER)).toHaveLength(1)
  })
})

it('drops answers that are not on this form and reads a blank as not answered', () => {
  const questions = MATCH_FORM.questions as Parameters<typeof toAnswers>[0]
  expect(toAnswers(questions, { gone: '3', scored: '0', climb: '', start: 'Left' })).toEqual({ scored: 0, start: 'Left' })
  expect(missingAnswer(questions, { climb: 'no' })).toBeNull()
})

it('scouts a pit: shows who is done, sends the report and a photo', async () => {
  const api = mockApi(base())
  show(<ScoutingDashboardPage />, '/scouting?tab=pits')
  expect(await screen.findByRole('button', { name: new RegExp(`${RED[1]}.*has a report`) })).toBeInTheDocument()
  await userEvent.click(screen.getByRole('button', { name: String(BLUE[0]) }))
  const form = within(await screen.findByRole('form', { name: 'Pit report' }))
  await userEvent.selectOptions(form.getByLabelText('Drivetrain'), 'Tank')
  await userEvent.click(form.getByRole('button', { name: 'Submit pit report' }))
  expect(await screen.findByText('Pit report submitted. Thank you!')).toBeInTheDocument()
  await userEvent.upload(screen.getByLabelText('Photos of the robot'), new File(['x'], 'robot.jpg', { type: 'image/jpeg' }))
  expect(await screen.findByText('Photo added.')).toBeInTheDocument()
  expect(api.writes().map((c) => [c.path, c.body])).toEqual([
    ['/workspace/scouting/pits', expect.objectContaining({ team_number: BLUE[0], answers: { drivetrain: 'Tank' }, form_id: null })],
    ['/workspace/scouting/photos', expect.objectContaining({ team_number: BLUE[0], image_base64: 'cGhvdG8=' })]])
})

it('an administrator adds a question and it is saved against the version they edited', async () => {
  const api = mockApi({ ...base(), 'POST /workspace/scouting/forms': { status: 201, body: MATCH_FORM } })
  show(<ScoutingFormTab />)
  const card = within(await screen.findByRole('region', { name: 'Match form' }))
  expect(card.getByRole('button', { name: 'Save match form' })).toBeDisabled()
  await userEvent.click(card.getByRole('button', { name: 'Add a question' }))
  await userEvent.type(card.getByLabelText('Question 4'), 'Robot tipped')
  await userEvent.selectOptions(card.getAllByLabelText('Answer')[3], 'yes_no')
  await userEvent.click(card.getByRole('button', { name: 'Move question 4 up' }))
  await userEvent.click(card.getByRole('button', { name: 'Save match form' }))
  expect(await screen.findByText(/Match form saved/)).toBeInTheDocument()
  expect(api.writes()[0].body).toMatchObject({ kind: 'match', based_on: 7 })
  expect((api.writes()[0].body as { questions: { label: string; id?: string }[] }).questions.map((q) => [q.label, q.id])).toEqual([
    ['Pieces scored', 'scored'], ['Climbed', 'climb'], ['Robot tipped', undefined], ['Start', 'start']])
})

describe("the team's notes on a match", () => {
  const routes = { 'GET /workspace/scouting/teams': { event_key: EVENT, teams: [
    notes(RED[0], { reports: 2, scouts: 2, profile: profile(4, 2), notes: [{ report_id: 1, match_key: MATCH, notes: 'pins well', answers: [], scout: 'Sky' }] }),
    ...[...RED.slice(1), ...BLUE].map((t) => notes(t))] } }

  it('shows ratings and notes to whoever may read scouting', async () => {
    mockApi(routes)
    show(<MatchNotebook eventKey={EVENT} red={RED} blue={BLUE} />)
    expect(await screen.findByText('pins well')).toBeInTheDocument()
    expect(screen.getAllByText('not scouted')).toHaveLength(5)
  })

  it('shows nothing to anyone else, and does not ask', async () => {
    const api = mockApi(routes)
    const { container } = show(<MatchNotebook eventKey={EVENT} red={RED} blue={BLUE} />, '/', BASE_SESSION)
    await Promise.resolve()
    expect(container).toBeEmptyDOMElement()
    expect(api.calls).toEqual([])
  })
})

describe('the match board', () => {
  it('counts down in words', () => {
    const minute = 60_000
    expect([0, 12, 65, 120, -6, 2 * 1440].map((m) => untilText(m * minute))).toEqual(
      ['now', 'in 12 min', 'in 1 h 5 min', 'in 2 h', '6 min ago', 'in 2 days'])
  })

  it('shows our next match, our side, partners, opponents and what scouts say of their defense', async () => {
    const next = MATCHES.matches.find((m) => !m.result)!
    const drive: SessionInfo = { ...BASE_SESSION, role: 'drive', role_label: 'Drive team',
      workspace: { team_number: next.red_team_numbers[0], team_name: 'Ours', verification_status: 'verified' },
      permissions: [...BASE_SESSION.permissions!, 'match_predictions', 'match_plan_view', 'scouting_view'] }
    mockApi({ ...base(), [`GET /predictions/matches/${next.match_key}/win-probability`]: WIN_PROBABILITY,
      [`POST /strategy/matches/${next.match_key}/recommend`]: RECOMMEND,
      'GET /workspace/scouting/teams': { event_key: EVENT, teams: [notes(next.blue_team_numbers[0], { reports: 2, profile: profile(4.5, 2) })] } })
    show(<MatchBoardPage />, '/drive-team/board', drive)
    const board = within(await screen.findByRole('region', { name: /Red alliance/ }))
    for (const team of [...next.red_team_numbers, ...next.blue_team_numbers]) expect(board.getByText(String(team))).toBeInTheDocument()
    expect(await board.findByText('defense 4.5 of 5')).toBeInTheDocument()
  })
})

it('says when a page is showing a saved copy, until it is loaded again', async () => {
  render(<SavedCopyNotice />)
  expect(screen.queryByRole('status')).toBeNull()
  noteAnswer(new Response('{}', { headers: { 'X-StratAI-Saved-At': '2099-03-01T15:00:00Z' } }))
  expect(await screen.findByText('No connection to StratAI.')).toBeInTheDocument()
  noteAnswer(new Response('{}'))
  expect(await screen.findByText('StratAI is answering again.')).toBeInTheDocument()
  await forgetSavedCopies()
  await waitFor(() => expect(screen.queryByRole('status')).toBeNull())
})

it("shows a scout's ten latest reports, and all of them when asked", async () => {
  const report = (n: number) => ({ report_id: n, event_key: EVENT, match_key: MATCH, team_number: n, submitted_at: '2099-03-01T15:00:00Z',
    defense_rating: 1, feeding_rating: null, notes: null, answers: [] })
  mockApi({ ...base(), 'GET /workspace/scouting/reports': Array.from({ length: 23 }, (_, n) => report(9000 + n)) })
  show(<ScoutingDashboardPage />)
  const card = (await screen.findByRole('heading', { name: 'Your submissions' })).closest('section')!
  await waitFor(() => expect(within(card).getAllByRole('row')).toHaveLength(11))
  await userEvent.click(within(card).getByRole('button', { name: 'Show all 23' }))
  expect(within(card).getAllByRole('row')).toHaveLength(24)
})
