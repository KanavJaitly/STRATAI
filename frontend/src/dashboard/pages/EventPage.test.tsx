import { screen, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { describe, expect, it } from 'vitest'

import { axeViolations, currentUrl, renderAt } from '../../test/dashboard'
import { ANALYSIS, EVENT, EVENTS, MATCHES, TEAMS } from '../../test/dashboardFixtures'
import { apiError, mockApi } from '../../test/mockApi'
import { EventPage } from './EventPage'

const PATTERN = '/events/:eventKey'

describe('EventPage (P8-M2 b)', () => {
  it('shows predicted rankings and playoff contenders from the analysis, with the ordering model and labels', async () => {
    const api = mockApi({ 'GET /events': EVENTS, [`GET /events/${EVENT}/analysis`]: ANALYSIS })
    const { container } = renderAt(PATTERN, `/events/${EVENT}`, <EventPage />)
    expect(await screen.findByRole('heading', { name: 'Synthetic Test Event' })).toBeInTheDocument()
    const ranking = await screen.findByRole('table', { name: /Team rankings/ })
    expect(within(ranking).getAllByRole('row')).toHaveLength(7)
    expect(within(ranking).getByText('not ranked')).toHaveAttribute('title', 'no EPA') // a null score is an absence, not a rank
    expect(within(ranking).queryByRole('cell', { name: /^6/ })).toBeNull()
    expect(within(ranking).queryByRole('columnheader', { name: /Defense/ })).toBeNull() // nobody has a rating: no empty column
    expect(screen.getByText(/EPA alone is used until/)).toBeInTheDocument()
    expect(within(ranking).getAllByText('likely captain')).toHaveLength(3)
    expect(screen.getByText('synthetic evidence')).toBeInTheDocument()
    expect(screen.getByText(/share of its scheduled matches that have a result/)).toBeInTheDocument()
    expect(api.calls.filter((c) => c.path.endsWith('/analysis'))).toHaveLength(1)
    expect(await axeViolations(container)).toEqual([])
  })

  it('names the scores-only rating and shows no EPA source for it', async () => {
    const analysis = { ...ANALYSIS, ordering: { ...ANALYSIS.ordering, model: 'score_rating', validation_status: 'not_validated' } }
    mockApi({ 'GET /events': EVENTS, [`GET /events/${EVENT}/analysis`]: analysis })
    renderAt(PATTERN, `/events/${EVENT}`, <EventPage />)
    const ranking = await screen.findByRole('table', { name: /Team rankings/ })
    expect(screen.getByText(/by their alliances’ match scores/)).toBeInTheDocument()
    expect(within(ranking).getByText('not ranked')).toHaveAttribute('title', 'no match on record')
    expect(screen.queryByText(/is used until/)).toBeNull()
  })

  it('shows model_not_loaded as an explained unavailable state, not a crash', async () => {
    mockApi({ 'GET /events': EVENTS, [`GET /events/${EVENT}/analysis`]: apiError(404, 'model_not_loaded',
      'No ranking_xgb_v2 (M5 v2) model of record is pinned/loadable.') })
    renderAt(PATTERN, `/events/${EVENT}`, <EventPage />)
    const notice = (await screen.findByText(/Prediction not available/)).closest('.refusal') as HTMLElement
    expect(notice).toHaveAttribute('role', 'status')
    expect(notice).toHaveTextContent('ranking_xgb_v2')
  })

  it('switches tabs through the URL, fetches each tab once, and keeps it', async () => {
    const api = mockApi({ 'GET /events': EVENTS, [`GET /events/${EVENT}/analysis`]: ANALYSIS,
      [`GET /events/${EVENT}/teams`]: TEAMS, [`GET /events/${EVENT}/matches`]: MATCHES })
    renderAt(PATTERN, `/events/${EVENT}`, <EventPage />)
    await screen.findByRole('table', { name: /Team rankings/ })
    await userEvent.click(screen.getByRole('tab', { name: 'Matches' }))
    expect(currentUrl()).toBe(`/events/${EVENT}?tab=matches`)
    const table = await screen.findByRole('table', { name: /Matches at/ })
    expect(within(table).getByText('not played yet')).toBeInTheDocument() // a withheld result shows its reason
    expect(within(table).getByRole('link', { name: 'Qual 1' })).toHaveAttribute('href', `/matches/${EVENT}_qm1`)
    await userEvent.click(screen.getByRole('tab', { name: 'Rankings' }))
    await screen.findByRole('table', { name: /Team rankings/ })
    expect(api.calls.filter((c) => c.path.endsWith('/analysis'))).toHaveLength(1)
  })

  it('moves focus with the arrow keys and opens a tab only on Enter or Space (manual activation, P8-R9)', async () => {
    const api = mockApi({ 'GET /events': EVENTS, [`GET /events/${EVENT}/analysis`]: ANALYSIS, [`GET /events/${EVENT}/teams`]: TEAMS,
      [`GET /events/${EVENT}/matches`]: MATCHES })
    renderAt(PATTERN, `/events/${EVENT}`, <EventPage />)
    await screen.findByRole('table', { name: /Team rankings/ })
    const first = screen.getByRole('tab', { name: 'Rankings' })
    first.focus()
    await userEvent.keyboard('{ArrowRight}') // to Matches: focus only
    expect(screen.getByRole('tab', { name: 'Matches' })).toHaveFocus()
    expect(screen.getByRole('tab', { name: 'Matches' })).toHaveAttribute('aria-selected', 'false')
    expect(first).toHaveAttribute('aria-selected', 'true')
    expect(currentUrl()).toBe(`/events/${EVENT}`) // nothing opened
    expect(api.calls.filter((c) => c.path.endsWith('/matches') || c.path.endsWith('/qualification-forecast'))).toHaveLength(0) // no fetch
    await userEvent.keyboard('{Enter}')
    expect(screen.getByRole('tab', { name: 'Matches' })).toHaveAttribute('aria-selected', 'true')
    expect(currentUrl()).toBe(`/events/${EVENT}?tab=matches`)
    await userEvent.keyboard('{End}') // Home/End also move focus only
    expect(screen.getByRole('tab', { name: 'Teams' })).toHaveFocus()
    await userEvent.keyboard('[Space]')
    expect(screen.getByRole('tab', { name: 'Teams' })).toHaveAttribute('aria-selected', 'true')
    expect(api.calls.filter((c) => c.path.endsWith('/teams'))).toHaveLength(1) // fetched once, and shared with the rankings
    expect(api.calls.filter((c) => c.path.endsWith('/matches'))).toHaveLength(1) // fetched once, on activation
  })

  it('passes the moment to the time-dependent routes', async () => {
    const api = mockApi({ 'GET /events': EVENTS, [`GET /events/${EVENT}/analysis`]: ANALYSIS })
    renderAt(PATTERN, `/events/${EVENT}?as_of=2099-03-01T08%3A00%3A00.000Z`, <EventPage />)
    await screen.findByRole('table', { name: /Team rankings/ })
    expect(api.calls.find((c) => c.path.endsWith('/analysis'))?.query.get('as_of')).toBe('2099-03-01T08:00:00.000Z')
  })

  it('sorts by any column, keeping a team without a number last instead of treating it as zero', async () => {
    const view = structuredClone(ANALYSIS)
    view.team_comparison.teams[0].epa.total = { ...view.team_comparison.teams[0].epa.total, value: null, absent_reason: 'no_prior_event' }
    mockApi({ 'GET /events': EVENTS, [`GET /events/${EVENT}/analysis`]: view })
    renderAt(PATTERN, `/events/${EVENT}`, <EventPage />)
    const ranking = await screen.findByRole('table', { name: /Team rankings/ })
    const teams = () => within(ranking).getAllByRole('rowheader').map((h) => h.textContent)
    await userEvent.click(within(ranking).getByRole('button', { name: /EPA/ }))
    expect(teams().at(-1)).toMatch(/^9901/)
    expect(teams()[0]).toMatch(/^9906/)
    await userEvent.click(within(ranking).getByRole('button', { name: /EPA/ })) // the other way round: still last
    expect(teams()[0]).toMatch(/^9902/)
    expect(teams().at(-1)).toMatch(/^9901/)
  })
})
