import { render, screen } from '@testing-library/react'
import { afterEach, expect, it, vi } from 'vitest'

import { mockApi } from '../test/mockApi'
import { MatchVideo } from './MatchVideo'

const PATH = 'GET /teams/9001/events/2099synth/match-video'
const STATS = { matches: 10, seen_share: 0.8, doubtful_matches: 2, defending_seconds: 12, defended_seconds: 4, own_zone_share: 0.5,
  middle_share: 0.3, opponent_zone_share: 0.2, distance_m: 100, top_speed_m_s: null, measured_at: '2099-04-01T00:00:00Z' }
const PEER = (team_number: number, defending_seconds: number) => ({ team_number, defending_seconds, defended_seconds: 4, distance_m: 100, top_speed_m_s: null })
const ZONE = (event_key: string | null, event_name: string | null, own_zone_share: number, middle_share: number, opponent_zone_share: number) =>
  ({ event_key, event_name, own_zone_share, middle_share, opponent_zone_share })

afterEach(() => vi.unstubAllGlobals())

it('credits the source, sets a number against the event, and says what is doubtful', async () => {
  mockApi({ [PATH]: { at_event: STATS, season: STATS, event_averages: { defending_seconds: 8.25, defended_seconds: null, distance_m: 90, top_speed_m_s: null }, peers: [PEER(9001, 12), PEER(9002, 30), PEER(9003, 1)],
    zones: [ZONE('2099synth', 'Synthetic Event', 0.5, 0.45, 0.05), ZONE(null, null, 0.4, 0.4, 0.2)] } })
  render(<MatchVideo eventKey="2099synth" team={9001} />)
  const card = await screen.findByRole('region', { name: 'Measured from match video' })
  expect(screen.getByRole('link', { name: 'FRC Vision Scout' })).toHaveAttribute('href', 'https://frcscout.app/')
  expect(card).toHaveTextContent('not part of StratAI\'s ratings or predictions')
  expect(card).toHaveTextContent('12.0 saverage 8.3 s')
  expect(card).toHaveTextContent('328 ft')
  expect(card).toHaveTextContent('In 2 of 10 matches')
  expect(screen.queryByText('Top speed')).toBeNull()
  expect(screen.getByRole('row', { name: /^Defending/ })).toHaveTextContent('2nd of 3')
  const zones = screen.getAllByRole('listitem')
  expect(zones[0]).toHaveTextContent("Synthetic Eventown zone 50%, middle 45%, opponents' zone 5%")
  expect(zones[1]).toHaveTextContent('Average robot here')
})

it('says when it shows the season instead of the event', async () => {
  mockApi({ [PATH]: { at_event: null, event_averages: null, season: STATS, peers: [], zones: [] } })
  render(<MatchVideo eventKey="2099synth" team={9001} />)
  expect(await screen.findByText('Whole 2099 season')).toBeInTheDocument()
})

it('shows nothing when nothing was measured', async () => {
  const api = mockApi({ [PATH]: { at_event: null, event_averages: null, season: null, peers: [], zones: [] } })
  const { container } = render(<MatchVideo eventKey="2099synth" team={9001} />)
  await vi.waitFor(() => expect(api.calls).toHaveLength(1))
  expect(container).toBeEmptyDOMElement()
})
