import { render, screen, within } from '@testing-library/react'
import { MemoryRouter } from 'react-router-dom'
import { afterEach, beforeEach, expect, it, vi } from 'vitest'

import type { TeamSkill } from '../auth/api'
import { axeViolations } from '../test/dashboard'
import { mockApi } from '../test/mockApi'
import { MatchKeys, SavedPlan } from './MatchBrief'
import { bestScorer, type Skills } from './skillWords'

// SYNTHETIC: teams 9901-9906 exist nowhere.
const state = vi.hoisted(() => ({ team: 9901, denied: [] as string[] }))
vi.mock('../auth/authState', () => ({ useAuth: () => ({ signedIn: true, can: (p: string) => !state.denied.includes(p), role: 'admin',
  session: { permissions: [], workspace: { team_number: state.team } } }) }))
beforeEach(() => { state.team = 9901; state.denied = [] })
afterEach(() => vi.unstubAllGlobals())

const RED = [9901, 9902, 9903]
const BLUE = [9904, 9905, 9906]
const skill = (standing: number | null): TeamSkill => ({ standing, value: standing, n: null, missing: standing === null ? 'no_value' : null })
const skills = (scoring: number | null, defense: number | null = null): Skills => ({ scoring: skill(scoring), auto: skill(null), endgame: skill(null),
  defense: skill(defense), feeding: skill(null), consistency: skill(null) })
const served = (scoring: Record<number, number | null>) => ({ event_key: '2099x', as_of: '2099-03-01T00:00:00Z', season: 2099, min_teams: 6, skills: [],
  teams: Object.entries(scoring).map(([t, s]) => ({ team_number: Number(t), skills: skills(s) })) })
const match = { matchKey: '2099x_qm1', eventKey: '2099x', red: RED, blue: BLUE, side: 'red' as const, asOf: null }
const page = (node: React.ReactNode) => render(<MemoryRouter>{node}</MemoryRouter>)

it('names the best scorer only when every robot on that side has a number, and breaks a tie by team number', () => {
  const of = (...s: (number | null)[]) => new Map(RED.map((t, i) => [t, skills(s[i])]))
  expect(bestScorer(RED, of(10, 90, 50))).toEqual({ team: 9902, standing: 90 })
  expect(bestScorer(RED, of(10, 90, null))).toBeNull()
  expect(bestScorer(RED, of(70, 20, 70))?.team).toBe(9901)
  expect(bestScorer([], new Map())).toBeNull()
})

it('shows who to stop, our best scorer and only the skills that have numbers', async () => {
  const api = mockApi({ 'GET /workspace/skills': served({ 9901: 40, 9902: 80, 9903: 20, 9904: 100, 9905: 60, 9906: 0 }) })
  const { container } = page(<MatchKeys match={match} />)
  expect((await screen.findByText('Stop this one')).closest('.key-robot')).toHaveTextContent('9904the best scorer at this event')
  expect(screen.getByText('Our best scorer').closest('.key-robot')).toHaveTextContent('9902scores better than 80% of teams here')
  const table = screen.getByRole('table')
  expect(within(table).getAllByRole('columnheader', { name: /Scoring|Defense|Auto/ })).toHaveLength(1)
  expect(within(table).getByRole('row', { name: /^9906/ })).toHaveTextContent('0') // a real 0 is a number
  expect(screen.getByText(/No numbers yet for auto, endgame, defense, feeding, consistency/)).toBeInTheDocument()
  expect(api.calls[0].query.has('as_of')).toBe(false)
  expect(await axeViolations(container)).toEqual([])
})

it('guesses nobody while a robot has no number, and does not call another alliance ours', async () => {
  state.team = 1
  mockApi({ 'GET /workspace/skills': served({ 9901: 40, 9902: 80, 9903: 20, 9904: 100, 9905: null, 9906: 10 }) })
  page(<MatchKeys match={match} />)
  expect((await screen.findByText("Blue's best scorer")).closest('.key-robot')).toHaveTextContent(/Not known until/)
  expect(screen.getByText("Red's best scorer").closest('.key-robot')).toHaveTextContent('9902')
  expect(screen.queryByText(/\(us\)|Our best/)).toBeNull()
})

it('asks for nothing its reader may not see', () => {
  state.denied = ['team_analytics', 'strategy_tools', 'match_plan_view']
  const api = mockApi({})
  const { container } = page(<><MatchKeys match={match} /><SavedPlan matchKey="2099x_qm1" side="red" canMake /></>)
  expect(container).toBeEmptyDOMElement()
  expect(api.calls).toHaveLength(0)
})

it("shows the plan saved for this alliance, never the other one's", async () => {
  const plan = (side: string, teams: number[], author: string) => ({ side, author, saved_at: '2099-03-01T09:00:00Z', strategy: { vocabulary: 'p6-strategy-v1',
    robots: teams.map((t, i) => (i === 0 ? { team_number: t, role: 'defense', defense_target: 9904, components: ['auto'] }
      : { team_number: t, role: 'scoring', components: ['auto', 'teleop', 'endgame'] })) } })
  mockApi({ 'GET /workspace/saved-plans': { match_key: '2099x_qm1', plans: [plan('blue', BLUE, 'Not Us'), plan('red', RED, 'Ada')] } })
  page(<SavedPlan matchKey="2099x_qm1" side="red" />)
  expect(await screen.findByText(/Defense on 9904/)).toHaveTextContent('scores in auto')
  expect(screen.getByText(/Saved by Ada/)).toBeInTheDocument()
  expect(screen.queryByText(/Not Us/)).toBeNull()
})
