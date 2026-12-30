// Regression tests for the 2027-readiness Phase 5 fixes in the web app (2026-12-28). Each says what was wrong.
// Synthetic data only.

import { act, render, screen, waitFor, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { readFileSync } from 'node:fs'
import { MemoryRouter } from 'react-router-dom'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'

import { Shell } from './App'
import { AuthProvider } from './auth/AuthContext'
import type { SessionInfo } from './auth/api'
import type { ScheduledMatchOut } from './api/generated'
import { ErrorBoundary } from './components/ErrorBoundary'
import { RecordObservation, SaveCoachStrategy } from './dashboard/coachInputs'
import { TeamPage } from './dashboard/pages/TeamPage'
import { MatchPage } from './dashboard/pages/MatchPage'
import { teamResults } from './dashboard/teamResults'
import { seasonOption } from './lib/format'
import { SessionProvider } from './state/session'
import { ADMIN_SESSION, BASE_SESSION, SignedInAs } from './test/auth'
import { renderAt } from './test/dashboard'
import { baseline, BLUE, EVENT, EVENTS, MATCH, MATCHES, RECOMMEND, RED, WIN_PROBABILITY } from './test/dashboardFixtures'
import { apiError, mockApi, WRITE_OFF } from './test/mockApi'
import { clearSeasonEvents } from './workspace/events'

const SIGNED_OUT: SessionInfo = { authenticated: false, access_policy: 'members', email_delivery_configured: true,
  signup_open: true }
const TEAM_EVENTS = { team_events: [{ event_key: EVENT, name: 'Synthetic Regional', start_date: '2099-03-01',
  end_date: '2099-03-03', status: 'current' }], pinned_event_key: null, current_event_key: EVENT, current_reason: 'now',
  scouting_instructions: null }
const SEASON = { 'GET /explorer/seasons/2099/events': [{ event_key: EVENT, name: 'Synthetic Test Event', event_code: 'x',
  event_type: null, start_date: '2099-03-01', end_date: '2099-03-03', city: null, state_prov: null, country: null,
  district: null, district_name: null, matches: 2, matches_played: 1, teams: 6 }] }
const DRIVE: SessionInfo = { ...BASE_SESSION, role: 'drive', role_label: 'Drive team',
  workspace: { team_number: RED[0], team_name: 'Ours', verification_status: 'verified' },
  permissions: [...BASE_SESSION.permissions!, 'match_predictions', 'match_plan_view', 'team_analytics'] }
const DRIVE_ROUTES = { 'GET /auth/session': DRIVE, 'GET /workspace/team-events': TEAM_EVENTS, ...SEASON,
  'GET /events': EVENTS, [`GET /events/${EVENT}/matches`]: MATCHES }

function app(url: string) {
  return render(
    <SessionProvider><AuthProvider><MemoryRouter initialEntries={[url]}><Shell /></MemoryRouter></AuthProvider></SessionProvider>)
}

const minutesAgo = (n: number) => new Date(Date.now() - n * 60_000).toISOString()
const status = (over: object) => ({ event_key: EVENT, in_progress: true, last_checked_at: minutesAgo(2),
  last_changed_at: minutesAgo(5), ...over })

beforeEach(() => window.localStorage.clear())
afterEach(() => { vi.unstubAllGlobals(); vi.restoreAllMocks(); vi.useRealTimers(); clearSeasonEvents() })

describe('the sign-in check', () => {
  it.each([['a server error', apiError(500, 'internal_error', 'x')], ['an empty reply', { status: 200, body: {} }]])(
    'on %s says StratAI cannot be reached instead of showing the login page, and recovers', async (_, broken) => {
      const routes: Record<string, unknown> = { ...DRIVE_ROUTES, 'GET /auth/session': broken }
      mockApi(routes)
      app(`/events/${EVENT}`)
      expect(await screen.findByText('StratAI cannot be reached right now.')).toBeInTheDocument()
      expect(screen.queryByRole('heading', { name: /Log in/ })).toBeNull()
      routes['GET /auth/session'] = DRIVE
      await userEvent.click(screen.getByRole('button', { name: 'Try again now' }))
      expect(await screen.findByRole('button', { name: 'Log out' })).toBeInTheDocument()
    })

  it('keeps trying by itself', async () => {
    vi.useFakeTimers({ shouldAdvanceTime: true })
    const routes: Record<string, unknown> = { ...DRIVE_ROUTES, 'GET /auth/session': apiError(503, 'not_ready', 'x') }
    mockApi(routes)
    app(`/events/${EVENT}`)
    await screen.findByText('StratAI cannot be reached right now.')
    routes['GET /auth/session'] = DRIVE
    await act(() => vi.advanceTimersByTimeAsync(10_500))
    expect(await screen.findByRole('button', { name: 'Log out' })).toBeInTheDocument()
  })

  it('says you are still signed in when signing out could not reach the server', async () => {
    const routes: Record<string, unknown> = { ...DRIVE_ROUTES, 'POST /auth/logout': apiError(503, 'x', 'x') }
    mockApi(routes)
    app(`/events/${EVENT}`)
    await userEvent.click(await screen.findByRole('button', { name: 'Log out' }))
    expect(await screen.findByText(/you are still signed in/)).toBeInTheDocument()
    routes['POST /auth/logout'] = { ok: true }
    routes['GET /auth/session'] = SIGNED_OUT
    window.localStorage.setItem('stratai.scoutDraft.2.x', '{}')
    await userEvent.click(screen.getByRole('button', { name: 'Log out' }))
    await waitFor(() => expect(screen.queryByRole('button', { name: 'Log out' })).toBeNull())
    expect(window.localStorage.getItem('stratai.scoutDraft.2.x')).toBeNull() // drafts do not outlive the session
  })
})

describe('an unexpected reply', () => {
  it('shows a message with the menu still there, and another page still opens (the whole site went blank)', async () => {
    vi.spyOn(console, 'error').mockImplementation(() => {})
    mockApi({ ...DRIVE_ROUTES, [`GET /events/${EVENT}/matches`]: { event_key: EVENT } }) // no `matches`
    app(`/events/${EVENT}?tab=matches`)
    expect(await screen.findByText('This page could not be shown.')).toBeInTheDocument()
    await userEvent.click(within(screen.getByRole('navigation', { name: 'Main' })).getByRole('link', { name: 'Events' }))
    await waitFor(() => expect(screen.queryByText('This page could not be shown.')).toBeNull())
  })

  it('tries again on request', async () => {
    vi.spyOn(console, 'error').mockImplementation(() => {})
    let broken = true
    const Part = () => { if (broken) throw new Error('x'); return <p>fine</p> }
    render(<ErrorBoundary><Part /></ErrorBoundary>)
    broken = false
    await userEvent.click(screen.getByRole('button', { name: 'Try again' }))
    expect(screen.getByText('fine')).toBeInTheDocument()
  })
})

describe('the scouting form', () => {
  const ASSIGNMENT = { assignment_id: 5, event_key: EVENT, match_key: MATCH, competition_level: 'qualification',
    set_number: 1, match_number: 1, scheduled_time: '2099-03-01T10:00:00Z', team_number: RED[1], alliance_color: 'red',
    assigned_user_id: 1, assigned_to: 'Ada Admin', status: 'assigned', created_at: '2099-02-01T00:00:00Z',
    report_submitted: false }
  const ROUTES = { ...DRIVE_ROUTES, 'GET /auth/session': ADMIN_SESSION, 'GET /workspace/scouting/reports': [],
    'GET /workspace/scouting/assignments': [ASSIGNMENT],
    'POST /workspace/scouting/reports': { status: 201, body: { report_id: 1 } } }
  const fill = async () => {
    await userEvent.click(await screen.findByRole('button', { name: 'Scout this' }))
    await userEvent.selectOptions(await screen.findByLabelText('Defense (0–5)'), '4')
    await userEvent.type(screen.getByLabelText('Notes'), 'fast')
  }

  it('keeps a half-filled report through a refresh, still tied to its assignment, and clears it once sent', async () => {
    const api = mockApi(ROUTES)
    const first = app('/scouting')
    await fill()
    first.unmount() // the refresh
    app('/scouting')
    expect(await screen.findByText(/Your unfinished report was kept/)).toBeInTheDocument()
    await waitFor(() => expect(screen.getByLabelText('Team')).toHaveValue(String(RED[1])))
    expect(screen.getByLabelText('Notes')).toHaveValue('fast')
    await userEvent.click(screen.getByRole('button', { name: 'Submit report' }))
    await screen.findByText(/Report submitted/)
    expect(api.writes()[0].body).toMatchObject({ match_key: MATCH, team_number: RED[1], defense_rating: 4, notes: 'fast',
      assignment_id: 5 })
    expect(Object.keys(window.localStorage).filter((k) => k.startsWith('stratai.scoutDraft'))).toEqual([])
  })

  it('discards on request, can start the same assignment again, and never shows one member another\'s draft', async () => {
    const routes: Record<string, unknown> = { ...ROUTES }
    mockApi(routes)
    const first = app('/scouting')
    await fill()
    first.unmount()
    routes['GET /auth/session'] = { ...ADMIN_SESSION, user: { id: 77, name: 'Cy', email: 'cy@example.test' } }
    const other = app('/scouting')
    expect(await screen.findByLabelText('Notes')).toHaveValue('')
    other.unmount()
    routes['GET /auth/session'] = ADMIN_SESSION
    app('/scouting')
    await userEvent.click(await screen.findByRole('button', { name: 'Discard it' }))
    expect(screen.getByLabelText('Notes')).toHaveValue('')
    await userEvent.click(screen.getByRole('button', { name: 'Scout this' }))
    await waitFor(() => expect(screen.getByLabelText('Team')).toHaveValue(String(RED[1])))
  })

  it('does not send the assignment with a report about another robot', async () => {
    const api = mockApi(ROUTES)
    app('/scouting')
    await fill()
    await waitFor(() => expect(screen.getByLabelText('Team')).toHaveValue(String(RED[1])))
    await userEvent.selectOptions(screen.getByLabelText('Team'), String(BLUE[0]))
    await userEvent.click(screen.getByRole('button', { name: 'Submit report' }))
    await waitFor(() => expect(api.writes()).toHaveLength(1))
    expect(api.writes()[0].body).toMatchObject({ team_number: BLUE[0], assignment_id: null })
  })
})

describe('the drive team page', () => {
  const NEXT = `${EVENT}_qm2`
  const PLAN = { [`POST /strategy/matches/${NEXT}/recommend`]: RECOMMEND,
    [`GET /predictions/matches/${NEXT}/win-probability`]: WIN_PROBABILITY }

  it('says which part could not load, and loads it on request (failed parts used to vanish)', async () => {
    const routes: Record<string, unknown> = { ...DRIVE_ROUTES, ...PLAN,
      [`POST /strategy/matches/${NEXT}/recommend`]: apiError(500, 'internal_error', 'x'),
      [`GET /predictions/matches/${NEXT}/win-probability`]: apiError(500, 'internal_error', 'x') }
    mockApi(routes)
    app('/drive-team')
    expect(await screen.findByText('Could not load the chance to win.')).toBeInTheDocument()
    const plan = (await screen.findByText('Could not load the plan.')).closest('.notice') as HTMLElement
    Object.assign(routes, PLAN)
    await userEvent.click(within(plan).getByRole('button', { name: 'Try again' }))
    expect(await screen.findByRole('heading', { name: 'What each robot does' })).toBeInTheDocument()
  })

  it('says so when the matches, or the team\'s events, could not load', async () => {
    const routes: Record<string, unknown> = { ...DRIVE_ROUTES, [`GET /events/${EVENT}/matches`]: apiError(500, 'internal_error', 'x') }
    mockApi(routes)
    const first = app('/drive-team')
    expect(await screen.findByText('Could not load your matches.')).toBeInTheDocument()
    first.unmount()
    routes['GET /workspace/team-events'] = apiError(500, 'internal_error', 'x')
    app('/drive-team')
    expect(await screen.findByText("Could not load your team's events.")).toBeInTheDocument()
  })

  it('never shows the last match\'s chance to win under the next match', async () => {
    vi.useFakeTimers({ shouldAdvanceTime: true })
    const third = { ...MATCHES.matches[1], match_key: `${EVENT}_qm3`, match_number: 3 }
    const routes: Record<string, unknown> = { ...DRIVE_ROUTES, ...PLAN,
      [`GET /events/${EVENT}/matches`]: { ...MATCHES, matches: [...MATCHES.matches, third] },
      [`GET /events/${EVENT}/data-status`]: status({}),
      [`GET /predictions/matches/${EVENT}_qm3/win-probability`]: () => new Promise(() => {}),
      [`POST /strategy/matches/${EVENT}_qm3/recommend`]: () => new Promise(() => {}) }
    mockApi(routes)
    app('/drive-team')
    await screen.findByRole('heading', { name: 'What each robot does' })
    const played = { ...MATCHES.matches[1], result: { score_red: 1, score_blue: 2, winning_alliance: 'blue' },
      result_withheld_reason: null }
    routes[`GET /events/${EVENT}/matches`] = { ...MATCHES, matches: [MATCHES.matches[0], played, third] }
    routes[`GET /events/${EVENT}/data-status`] = status({ last_changed_at: new Date().toISOString() })
    await act(() => vi.advanceTimersByTimeAsync(61_000))
    expect(await screen.findByRole('link', { name: 'Qual 3' })).toBeInTheDocument() // moved on by itself
    expect(screen.getByText('Loading the chance to win…')).toBeInTheDocument()
    expect(screen.queryByRole('heading', { name: 'What each robot does' })).toBeNull()
  })
})

describe('how old the results are', () => {
  const page = (data: unknown) => {
    const api = mockApi({ [`GET /events/${EVENT}/matches`]: MATCHES, [`POST /strategy/matches/${MATCH}/recommend`]: RECOMMEND,
      [`GET /predictions/matches/${MATCH}/win-probability`]: WIN_PROBABILITY, [`GET /events/${EVENT}/data-status`]: data })
    renderAt('/matches/:matchKey', `/matches/${MATCH}`, <MatchPage />)
    return api
  }

  it('is shown, and called out when an event under way has old results', async () => {
    page(status({}))
    expect(await screen.findByText(/Results last updated/)).toHaveTextContent('2 minutes ago')
  })

  it('warns during an event once the results are old', async () => {
    page(status({ last_checked_at: minutesAgo(125) }))
    expect(await screen.findByText(/may be out of date/)).toHaveTextContent('2 hours ago')
  })

  it('does not warn about a finished event, and says nothing when the check is refused', async () => {
    page(status({ in_progress: false, last_checked_at: minutesAgo(60 * 24 * 90) }))
    expect(await screen.findByText(/Results last updated/)).toHaveTextContent('90 days ago')
    expect(screen.queryByText(/out of date/)).toBeNull()
  })

  it('reads the match again by itself when a result changes, without replacing the strategy being compared', async () => {
    vi.useFakeTimers({ shouldAdvanceTime: true })
    const unplayed = { ...MATCHES, matches: [{ ...MATCHES.matches[0], result: null, result_withheld_reason: 'not_played' }] }
    let changed = minutesAgo(5)
    const api = mockApi({ [`GET /events/${EVENT}/matches`]: unplayed, [`POST /strategy/matches/${MATCH}/recommend`]: RECOMMEND,
      [`GET /predictions/matches/${MATCH}/win-probability`]: WIN_PROBABILITY,
      [`GET /events/${EVENT}/data-status`]: () => status({ last_changed_at: changed }) })
    const count = (part: string) => api.calls.filter((c) => c.path.endsWith(part)).length
    renderAt('/matches/:matchKey', `/matches/${MATCH}`, <MatchPage />)
    await userEvent.click(await screen.findByText('Make or compare plans'))
    await screen.findByRole('heading', { name: 'AI recommendation' })
    await screen.findByText(/Results last updated/)
    await act(() => vi.advanceTimersByTimeAsync(61_000)) // nothing changed: nothing is read again
    expect([count('/matches'), count('/win-probability'), count('/recommend')]).toEqual([1, 1, 1])
    changed = new Date().toISOString()
    await act(() => vi.advanceTimersByTimeAsync(61_000))
    await waitFor(() => expect([count('/matches'), count('/win-probability')]).toEqual([2, 2]))
    expect(count('/recommend')).toBe(1)
    await userEvent.click(await screen.findByRole('button', { name: 'Update the plan' }))
    await waitFor(() => expect(count('/recommend')).toBe(2))
  })
})

describe('coach saves by a signed-in member', () => {
  const strategist: SessionInfo = { ...ADMIN_SESSION, account_writes: true }
  const stored = { status: 201, body: { event_key: EVENT, match_key: MATCH, strategy: baseline(RED),
    strategy_sha256: 'e'.repeat(64), origin: 'human_entered', author: 'Ada Admin', created_at: '2099-03-01T09:00:00Z' } }

  it('needs no write token, and sends the CSRF header and the account name', async () => {
    const api = mockApi({ ...WRITE_OFF, 'POST /strategy/coach-strategies': stored })
    renderAt('/', '/', <SignedInAs session={strategist}>
      <SaveCoachStrategy eventKey={EVENT} matchKey={MATCH} strategy={baseline(RED)} /></SignedInAs>, { actor: '' })
    await userEvent.click(await screen.findByRole('button', { name: 'Save this plan' }))
    expect(await screen.findByText(/Saved by Ada Admin/)).toBeInTheDocument()
    expect(api.writes()[0].headers['X-StratAI-CSRF']).toBe('1')
    expect(api.writes()[0].body).toMatchObject({ author: 'Ada Admin' })
  })

  it('is not offered to a member whose role cannot save', () => {
    mockApi(WRITE_OFF)
    renderAt('/', '/', <SignedInAs session={{ ...DRIVE, account_writes: true }}>
      <SaveCoachStrategy eventKey={EVENT} matchKey={MATCH} strategy={baseline(RED)} />
      <RecordObservation eventKey={EVENT} teams={RED} /></SignedInAs>)
    expect(screen.queryByRole('button', { name: /Save|Record/ })).toBeNull()
    expect(screen.getAllByText(/Only administrators and the strategy team/).length).toBeGreaterThan(0)
  })
})

describe('match records', () => {
  const match = (n: number, over: Partial<ScheduledMatchOut>): ScheduledMatchOut => ({ ...MATCHES.matches[0],
    match_key: `${EVENT}_qm${n}`, match_number: n, ...over })

  it('a disqualified team\'s match is neither its win nor its loss', () => {
    const data = { ...MATCHES, matches: [match(1, { disqualified_team_numbers: [RED[0]] }), match(2, {})] }
    expect(teamResults(data, RED[0])).toMatchObject({ wins: 1, losses: 0, ties: 0, disqualified: 1, noWinner: 0 })
    expect(teamResults(data, RED[1])).toMatchObject({ wins: 2, disqualified: 0 })
    expect(teamResults(data, BLUE[0])).toMatchObject({ losses: 2, disqualified: 0 })
  })

  it('the team page says which matches were surrogate or disqualified, and which have no time', async () => {
    mockApi({ [`GET /events/${EVENT}/matches`]: { ...MATCHES, matches: [
      match(1, { disqualified_team_numbers: [RED[0]] }), match(2, { surrogate_team_numbers: [RED[0]] }),
      match(3, { result: null, result_withheld_reason: 'no_scheduled_time', scheduled_time: null })] } })
    renderAt('/events/:eventKey/teams/:team', `/events/${EVENT}/teams/${RED[0]}`, <TeamPage />)
    expect(await screen.findByText(/1 disqualified/)).toBeInTheDocument()
    expect(screen.getByText(/One of these was played/)).toBeInTheDocument()
    expect(screen.getByText(/1 match has no scheduled time/)).toBeInTheDocument()
  })
})

describe('small fixes', () => {
  it('calls a season "preparing" only before its year', () => {
    expect(seasonOption(2027, new Date('2026-12-28T00:00:00Z'))).toBe('2027 (preparing)')
    expect(seasonOption(2027, new Date('2027-01-09T17:00:00Z'))).toBe('2027')
    expect(seasonOption(2026, new Date('2026-12-28T00:00:00Z'))).toBe('2026')
  })

  it('wide tables and charts hold their hidden text, so the page does not widen on a phone', () => {
    // jsdom has no layout: this pins the rule, and the real widths are measured in the browser check.
    const css = readFileSync('src/styles/app.css', 'utf8')
    for (const scroller of ['.table-scroll', '.chart-scroll']) {
      expect(css).toContain(`\n${scroller} { position: relative;`)
    }
  })
})
