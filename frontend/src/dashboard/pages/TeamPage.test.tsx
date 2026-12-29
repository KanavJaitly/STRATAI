import { screen, within } from '@testing-library/react'
import { describe, expect, it } from 'vitest'

import { axeViolations, renderAt } from '../../test/dashboard'
import { EVENT, MATCHES, METRICS, RED, STRENGTH } from '../../test/dashboardFixtures'
import { apiError, mockApi } from '../../test/mockApi'
import { TeamPage } from './TeamPage'

const PATTERN = '/events/:eventKey/teams/:team'
const TEAM = RED[0]

describe('TeamPage (P8-M3)', () => {
  it('shows strength, history and stored metrics from their own routes, with absences and the INTERIM caveat', async () => {
    mockApi({ [`GET /teams/${TEAM}/events/${EVENT}/strength`]: STRENGTH, [`GET /teams/${TEAM}/events/${EVENT}/metrics`]: METRICS,
      [`GET /events/${EVENT}/matches`]: MATCHES })
    const { container } = renderAt(PATTERN, `/events/${EVENT}/teams/${TEAM}`, <TeamPage />)
    expect(await screen.findByRole('heading', { name: 'Strength' })).toBeInTheDocument()
    expect(screen.getAllByText(/too few observations: fewer than 2 scouting observations/).length).toBeGreaterThan(0)
    expect(screen.getAllByText(/estimate/).length).toBeGreaterThan(0)
    expect(await screen.findByRole('heading', { name: 'Performance history at this event' })).toBeInTheDocument()
    expect(screen.getByText(/1 played: 1 won, 0 tied, 0 lost/)).toBeInTheDocument()
    expect(screen.getByText(/1 without a result at this moment/)).toBeInTheDocument()
    // the chart plots the alliance's score only for the played match
    const chart = screen.getByRole('img', { name: /Alliance score in each match/ })
    expect(chart).toHaveAccessibleName(/1 value in points.*1 missing/)
    expect(await screen.findByRole('heading', { name: /Stored metrics/ })).toBeInTheDocument()
    expect(screen.getByText(/including matches after any moment chosen above/)).toBeInTheDocument()
    expect(await axeViolations(container)).toEqual([])
  })

  it('labels the season auto-points chart and lists a missing event as missing', async () => {
    mockApi({ [`GET /teams/${TEAM}/events/${EVENT}/strength`]: STRENGTH, [`GET /teams/${TEAM}/events/${EVENT}/metrics`]: METRICS,
      [`GET /events/${EVENT}/matches`]: MATCHES })
    renderAt(PATTERN, `/events/${EVENT}/teams/${TEAM}`, <TeamPage />)
    const figure = (await screen.findByText('Average auto points by event this season')).closest('figure') as HTMLElement
    expect(within(figure).getByText(/missing \(no_matches_with_a_score_breakdown_before_as_of\)/)).toBeInTheDocument()
  })

  it('shows each part\'s own refusal independently', async () => {
    mockApi({ [`GET /teams/${TEAM}/events/${EVENT}/strength`]: apiError(404, 'epa_source_not_loaded', 'not loaded'),
      [`GET /teams/${TEAM}/events/${EVENT}/metrics`]: apiError(404, 'metrics_not_computed', 'not computed'),
      [`GET /events/${EVENT}/matches`]: MATCHES })
    renderAt(PATTERN, `/events/${EVENT}/teams/${TEAM}`, <TeamPage />)
    expect(await screen.findByText(/EPA source not loaded/)).toBeInTheDocument()
    expect(await screen.findByText(/Metrics not computed yet/)).toBeInTheDocument()
    expect(await screen.findByRole('heading', { name: 'Performance history at this event' })).toBeInTheDocument()
  })

  it('rejects a non-numeric team without calling the API', () => {
    const api = mockApi({})
    renderAt(PATTERN, `/events/${EVENT}/teams/abc`, <TeamPage />)
    expect(screen.getByRole('heading', { name: 'Team not found' })).toBeInTheDocument()
    expect(api.calls.filter((c) => !c.path.startsWith('/human-inputs'))).toHaveLength(0)
  })

  it('counts a played match without a recorded winner separately, never as a loss', async () => {
    const noWinner = { ...MATCHES, matches: [{ ...MATCHES.matches[0], result: { score_red: 50, score_blue: 50, winning_alliance: null } }] }
    mockApi({ [`GET /teams/${TEAM}/events/${EVENT}/strength`]: STRENGTH, [`GET /teams/${TEAM}/events/${EVENT}/metrics`]: METRICS,
      [`GET /events/${EVENT}/matches`]: noWinner })
    renderAt(PATTERN, `/events/${EVENT}/teams/${TEAM}`, <TeamPage />)
    expect(await screen.findByText(/1 played: 0 won, 0 tied, 0 lost/)).toBeInTheDocument()
    expect(screen.getByText(/1 without a recorded winner/)).toBeInTheDocument()
  })

  const season = (events: object[]) => ({ season: 2099, team: { team_number: TEAM, name: 'x', city: null, state_province: null,
    country: null, rookie_year: null }, events })
  const at = (event_key: string, name: string, results: object | null | undefined) => ({ event_key, name, start_date: '2099-03-01',
    end_date: null, results })
  const PAGE = { [`GET /teams/${TEAM}/events/${EVENT}/strength`]: STRENGTH, [`GET /teams/${TEAM}/events/${EVENT}/metrics`]: METRICS,
    [`GET /events/${EVENT}/matches`]: MATCHES }
  const SEASON_PATH = `GET /explorer/teams/${TEAM}/seasons/2099`

  it("lists the team's events this season with its results, each linking to its page there", async () => {
    mockApi({ ...PAGE, [SEASON_PATH]: season([
      at('2099early', 'Early Event', { played: 12, wins: 8, ties: 1, losses: 2, disqualified: 1, no_winner: 0, average_score: 101.26 }),
      at(EVENT, 'This One', { played: 1, wins: 1, ties: 0, losses: 0, disqualified: 0, no_winner: 0, average_score: 60 }),
      at('2099next', 'Next Event', null)]) })
    const { container } = renderAt(PATTERN, `/events/${EVENT}/teams/${TEAM}`, <TeamPage />)
    const card = (await screen.findByRole('heading', { name: 'Events in 2099' })).closest('section') as HTMLElement
    const [early, here, next] = within(card).getAllByRole('row').slice(1)
    expect(within(early).getByRole('link', { name: 'Early Event' })).toHaveAttribute('href', `/events/2099early/teams/${TEAM}`)
    expect(early).toHaveTextContent('8-2-11 DQ') // the record, then the note on its own line
    expect(early).toHaveTextContent('101.3')
    expect(within(here).queryByRole('link')).toBeNull()
    expect(here).toHaveTextContent('this event')
    expect(next).toHaveTextContent('no results yet')
    expect(next).not.toHaveTextContent('0-0-0')
    expect(await axeViolations(container)).toEqual([])
  })

  it('says so when this is the only event, and copes with a server that does not send results yet', async () => {
    mockApi({ ...PAGE, [SEASON_PATH]: season([at(EVENT, 'This One', undefined)]) })
    const first = renderAt(PATTERN, `/events/${EVENT}/teams/${TEAM}`, <TeamPage />)
    expect(await screen.findByText(/No other 2099 event with a match schedule yet/)).toBeInTheDocument()
    first.unmount()
    mockApi({ ...PAGE, [SEASON_PATH]: season([at('2099early', 'Early Event', undefined), at(EVENT, 'This One', undefined)]) })
    renderAt(PATTERN, `/events/${EVENT}/teams/${TEAM}`, <TeamPage />)
    expect(await screen.findByRole('link', { name: 'Early Event' })).toBeInTheDocument()
  })

  it('does not show the season list for a past moment, because it is as of now', async () => {
    const api = mockApi({ ...PAGE, [SEASON_PATH]: season([]) })
    renderAt(PATTERN, `/events/${EVENT}/teams/${TEAM}?as_of=2099-03-01T10:00:00Z`, <TeamPage />)
    await screen.findByRole('heading', { name: 'Performance history at this event' })
    expect(screen.queryByRole('heading', { name: 'Events in 2099' })).toBeNull()
    expect(api.calls.some((c) => c.path.startsWith('/explorer/teams'))).toBe(false)
  })
})
