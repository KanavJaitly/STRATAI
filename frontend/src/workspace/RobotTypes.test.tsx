import { render, screen } from '@testing-library/react'
import { MemoryRouter } from 'react-router-dom'
import { afterEach, beforeEach, expect, it, vi } from 'vitest'

import type { TeamType } from '../auth/api'
import { axeViolations } from '../test/dashboard'
import { mockApi } from '../test/mockApi'
import { RobotTypes, TeamTypeLine } from './RobotTypes'

const state = vi.hoisted(() => ({ allowed: true }))
vi.mock('../auth/authState', () => ({ useAuth: () => ({ can: () => state.allowed, session: { workspace: { team_number: 11 } } }) }))

const team = (team_number: number, over: Partial<TeamType> = {}): TeamType => ({ team_number, type: 'scorer', sure: true,
  missing: null, matches_watched: 6, matches_defended: 0, matches_fed: 0, ...over })
const DATA = { event_key: '2027x', as_of: '2027-03-01T00:00:00Z', validation_status: 'not_validated', min_matches: 3,
  teams: [team(11, { type: 'defender', matches_defended: 5 }), team(25, { sure: false }),
    team(41, { type: null, sure: false, missing: 'too_few_matches', matches_watched: 1 })],
  types: [{ type: 'defender', teams: 1, matches_played: 8, matches_won: 6 }, { type: 'scorer', teams: 1, matches_played: 0, matches_won: 0 },
    { type: 'feeder', teams: 0, matches_played: 0, matches_won: 0 }] }

beforeEach(() => { state.allowed = true; mockApi({ 'GET /workspace/robot-types': DATA }) })
afterEach(() => vi.unstubAllGlobals())
const page = (node: React.ReactNode) => render(<MemoryRouter>{node}</MemoryRouter>)

it('lists the types with their share of wins, marks close calls, and names who to watch more', async () => {
  const { container } = page(<RobotTypes eventKey="2027x" asOf={null} />)
  expect(await screen.findByRole('row', { name: /^Defender/ })).toHaveTextContent(/11.*75%6 of 8/)
  expect(screen.getByRole('row', { name: /^Scorer/ })).toHaveTextContent(/25\s*\?none played/)
  expect(screen.queryByRole('row', { name: /^Feeder/ })).toBeNull()
  expect(screen.getByText(/watch these more: 41/)).toBeInTheDocument()
  expect(await axeViolations(container)).toEqual([])
})

it('says on a team page what the type rests on, or how much is missing', async () => {
  page(<><TeamTypeLine eventKey="2027x" team={11} asOf={null} /><TeamTypeLine eventKey="2027x" team={25} asOf={null} />
    <TeamTypeLine eventKey="2027x" team={41} asOf={null} /></>)
  expect((await screen.findByText(/defended in 5 of 6 matches we watched/)).closest('p')).toHaveTextContent('Robot type: defender')
  expect(screen.getByText('probably scorer')).toBeInTheDocument()
  expect(screen.getByText(/watched 1 of its matches; it takes 3/).closest('p')).toHaveTextContent('not known yet')
})

it('asks for nothing when the member may not see scouting', () => {
  state.allowed = false
  const api = mockApi({})
  const { container } = page(<TeamTypeLine eventKey="2027x" team={11} asOf={null} />)
  expect(container).toBeEmptyDOMElement()
  expect(api.calls).toHaveLength(0)
})
