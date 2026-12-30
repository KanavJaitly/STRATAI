import { screen } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { describe, expect, it } from 'vitest'

import { axeViolations, currentUrl, renderAt } from '../../test/dashboard'
import { EVENTS } from '../../test/dashboardFixtures'
import { apiError, mockApi } from '../../test/mockApi'
import { EventsPage } from './EventsPage'

describe('EventsPage (P8-M2 a)', () => {
  it('lists the season from GET /events, sorted by start date, with links to each event', async () => {
    const api = mockApi({ 'GET /events': EVENTS })
    const { container } = renderAt('/', '/?season=2099', <EventsPage />)
    expect(await screen.findByRole('link', { name: 'Synthetic Test Event' })).toHaveAttribute('href', '/events/2099test')
    expect(api.calls.find((c) => c.path === '/events')?.query.get('season')).toBe('2099')
    const rows = screen.getAllByRole('row').slice(1).map((r) => r.textContent)
    expect(rows[0]).toContain('Another Synthetic Event') // 2099-02-01 before 2099-03-01
    expect(screen.queryByText(/no dates/)).toBeNull() // both events have a start date
    expect(await axeViolations(container)).toEqual([])
  })

  it('filters by search text and says when nothing matches', async () => {
    mockApi({ 'GET /events': EVENTS })
    renderAt('/', '/?season=2099', <EventsPage />)
    await screen.findByText('Synthetic Test Event')
    await userEvent.type(screen.getByRole('searchbox'), 'zzz')
    expect(screen.getByText(/No event matches/)).toBeInTheDocument()
  })

  it('says a season has no events, rather than showing an empty table', async () => {
    mockApi({ 'GET /events': { ...EVENTS, events: [] } })
    renderAt('/', '/?season=2099', <EventsPage />)
    expect(await screen.findByText(/StratAI has no events for 2099/)).toBeInTheDocument()
  })

  it('opens on the current year, and moves once to the previous year when the current year has no events', async () => {
    const year = new Date().getUTCFullYear()
    const api = mockApi({ 'GET /events': (request: { query: URLSearchParams }) =>
      (request.query.get('season') === String(year) ? { ...EVENTS, events: [] } : EVENTS) })
    renderAt('/', '/', <EventsPage />)
    expect(await screen.findByRole('link', { name: 'Synthetic Test Event' })).toBeInTheDocument()
    expect(currentUrl()).toBe(`/?season=${year - 1}`)
    expect(screen.getByRole('heading', { name: `All ${year - 1} events` })).toBeInTheDocument()
    expect(api.calls.filter((c) => c.path === '/events').map((c) => c.query.get('season')))
      .toEqual([String(year), String(year - 1)]) // one step back, no further
  })

  it('stays on the current year when it has events', async () => {
    const year = new Date().getUTCFullYear()
    mockApi({ 'GET /events': EVENTS })
    renderAt('/', '/', <EventsPage />)
    expect(await screen.findByRole('link', { name: 'Synthetic Test Event' })).toBeInTheDocument()
    expect(currentUrl()).toBe('/')
    expect(screen.getByRole('heading', { name: `All ${year} events` })).toBeInTheDocument()
  })

  it('never moves away from a season named in the URL, even an empty one', async () => {
    const api = mockApi({ 'GET /events': { ...EVENTS, events: [] } })
    renderAt('/', '/?season=2099', <EventsPage />)
    expect(await screen.findByText(/StratAI has no events for 2099/)).toBeInTheDocument()
    expect(currentUrl()).toBe('/?season=2099')
    expect(api.calls.filter((c) => c.path === '/events')).toHaveLength(1)
  })

  it('keeps the chosen season in the URL', async () => {
    mockApi({ 'GET /events': EVENTS })
    renderAt('/', '/?season=2099', <EventsPage />)
    await userEvent.selectOptions(await screen.findByRole('combobox', { name: 'Season' }), '2025')
    expect(currentUrl()).toBe('/?season=2025')
  })

  it('shows a failure with a retry', async () => {
    mockApi({ 'GET /events': apiError(500, 'internal_error', 'Internal server error') })
    renderAt('/', '/?season=2099', <EventsPage />)
    expect(await screen.findByRole('alert')).toHaveTextContent('Something went wrong')
    expect(screen.getByRole('button', { name: 'Retry' })).toBeInTheDocument()
  })

  it('puts finished events after the ones on now or ahead, and shows a long list only when asked', async () => {
    const event = (n: number, start: string) => ({ ...EVENTS.events[0], event_key: `e${n}`, name: `Event ${n}`, start_date: start, end_date: start })
    mockApi({ 'GET /events': { ...EVENTS, events: [event(1, '2001-03-01'), ...Array.from({ length: 30 }, (_, i) => event(i + 2, '2099-03-01'))] } })
    renderAt('/', '/?season=2099', <EventsPage />)
    expect(await screen.findByRole('link', { name: 'Event 2' })).toBeInTheDocument()
    expect(screen.queryByRole('link', { name: 'Event 1' })).toBeNull()
    await userEvent.click(screen.getByRole('button', { name: 'Show all 31 events' }))
    expect(screen.getAllByRole('row').at(-1)).toHaveTextContent('Event 1')
  })
})
