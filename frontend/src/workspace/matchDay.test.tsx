import { render, screen } from '@testing-library/react'
import { MemoryRouter } from 'react-router-dom'
import { afterEach, beforeEach, expect, it, vi } from 'vitest'

import type { CoverageRobot } from '../auth/api'
import { axeViolations } from '../test/dashboard'
import { mockApi } from '../test/mockApi'
import { PredictionScorecardCard } from './PredictionScorecard'
import { ScoutingCoverageCard } from './ScoutingCoverage'

const state = vi.hoisted(() => ({ allowed: true }))
vi.mock('../auth/authState', () => ({ useAuth: () => ({ signedIn: true, can: () => state.allowed, session: { workspace: { team_number: 11 } } }) }))
beforeEach(() => { state.allowed = true })
afterEach(() => vi.unstubAllGlobals())
const page = (node: React.ReactNode) => render(<MemoryRouter>{node}</MemoryRouter>)

const name = (n: number) => ({ match_key: `2027x_qm${n}`, competition_level: 'qualification', set_number: 1, match_number: n })
const robot = (team_number: number, over: Partial<CoverageRobot> = {}): CoverageRobot => ({ team_number, with_us: true, our_match: '2027x_qm9',
  matches_watched: 1, defense_ratings: 0, feeding_ratings: 2, short_of: ['defense'], watch: true, watch_in: ['2027x_qm7'], ...over })
const coverage = (robots: CoverageRobot[]) => mockApi({ 'GET /workspace/scouting/coverage': { event_key: '2027x', team_number: 11, next_matches: 3,
  ratings_needed: 2, matches_needed: 3, robots, matches: [7, 9].map((n) => ({ ...name(n), scheduled_time: '2027-03-01T00:00:00Z' })) } })

it('lists the robots to watch, what is missing and where, and those already seen enough', async () => {
  coverage([robot(11), robot(254, { with_us: false, short_of: ['defense', 'feeding'], watch_in: [] }),
    robot(41, { watch: false, matches_watched: 4, short_of: ['feeding'] }), robot(25, { watch: false, short_of: [] })])
  const { container } = page(<ScoutingCoverageCard eventKey="2027x" />)
  expect(await screen.findByRole('row', { name: /^11/ })).toHaveTextContent(/us.*?defenseseen in 1 match\s*Qual 7\s*Qual 9/)
  expect(screen.getByRole('row', { name: /^254/ })).toHaveTextContent(/against us\s*defense and feeding.*no match left before ours/)
  expect(screen.queryByRole('row', { name: /^(41|25)\b/ })).toBeNull()
  expect(screen.getByText(/a scout to spare: 41 \(feeding\)\./)).toBeInTheDocument()
  expect(await axeViolations(container)).toEqual([])
})

it('says when every robot is covered, and when we have no match left', async () => {
  coverage([robot(25, { watch: false, short_of: [] })])
  page(<ScoutingCoverageCard eventKey="2027x" />)
  expect(await screen.findByText(/enough on every robot/)).toBeInTheDocument()
  coverage([])
  page(<ScoutingCoverageCard eventKey="2027y" />)
  expect(await screen.findByText(/Team 11 has no matches left/)).toBeInTheDocument()
})

const card = (over: object) => mockApi({ 'GET /workspace/prediction-scorecard': { event_key: '2027x', as_of: '2027-03-01T00:00:00Z',
  all: { matches: 3, right: 2, expected_right: 2.2 }, strong: { matches: 2, right: 2, expected_right: 1.6 },
  close: { matches: 1, right: 0, expected_right: 0.6 }, left_out: { even: 1, no_number: 0, tied: 1 }, enough_to_judge: false,
  min_to_judge: 20, tuned_on_this_season: false, matches: [
    { ...name(1), favorite: 'red', chance: 0.8, winner: 'red', right: true, left_out: null },
    { ...name(2), favorite: null, chance: 0.5, winner: 'blue', right: null, left_out: 'even' }], ...over } })

it('says how often it was right, what it expected, and that few matches prove nothing', async () => {
  card({})
  const { container } = page(<PredictionScorecardCard eventKey="2027x" asOf={null} />)
  expect((await screen.findByText('2 of 3')).closest('p')).toHaveTextContent(/matches \(67%\)\. Its own chances said to expect about 2\./)
  expect(screen.getByText(/too few matches to judge by: wait for at least 20/)).toBeInTheDocument()
  expect(screen.getByText('Not counted: 1 too close to call, 1 tied.')).toBeInTheDocument()
  expect(screen.getByRole('row', { name: /Qual 1/, hidden: true })).toHaveTextContent(/Red 80%\s*Red\s*Yes/)
  expect(await axeViolations(container)).toEqual([])
})

it('gives no percentage without a finished match, and asks for nothing without permission', async () => {
  const none = { matches: 0, right: 0, expected_right: 0 }
  card({ all: none, strong: none, close: none, left_out: { even: 0, no_number: 0, tied: 0 }, matches: [] })
  const { container, unmount } = page(<PredictionScorecardCard eventKey="2027x" asOf={null} />)
  expect(await screen.findByText(/No finished match/)).toBeInTheDocument()
  expect(container).not.toHaveTextContent('%')
  unmount()
  state.allowed = false
  const api = mockApi({})
  expect(page(<PredictionScorecardCard eventKey="2027x" asOf={null} />).container).toBeEmptyDOMElement()
  expect(api.calls).toHaveLength(0)
})
