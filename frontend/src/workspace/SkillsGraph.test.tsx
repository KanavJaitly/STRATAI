import { render, screen, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { afterEach, beforeEach, expect, it, vi } from 'vitest'

import type { TeamSkill } from '../auth/api'
import { axeViolations } from '../test/dashboard'
import { mockApi } from '../test/mockApi'
import { SkillsGraph } from './SkillsGraph'

const state = vi.hoisted(() => ({ allowed: true }))
vi.mock('../auth/authState', () => ({ useAuth: () => ({ can: () => state.allowed, session: {} }) }))

const has = (standing: number, value = 3, n: number | null = 4): TeamSkill => ({ standing, value, n, missing: null })
const team = (team_number: number, over: object = {}) => ({ team_number, skills: { scoring: has(80, 0.4), auto: has(60),
  endgame: has(40), defense: has(0, 0), feeding: has(20), consistency: has(100, 91), ...over } })
const DATA = { event_key: '2027x', as_of: '2027-03-01T00:00:00Z', season: 2027, min_teams: 6,
  skills: [['scoring', 'score_rating'], ['auto', 'own_scouts'], ['endgame', 'own_scouts'], ['defense', 'own_scouts'],
    ['feeding', 'own_scouts'], ['consistency', 'event_scores']].map(([skill, source]) => ({ skill, source, teams_with_a_value: 8 })),
  teams: [team(11), team(25, { feeding: { standing: null, value: null, n: 1, missing: 'too_few_reports' } })] }

beforeEach(() => { state.allowed = true; mockApi({ 'GET /workspace/skills': DATA }) })
afterEach(() => vi.unstubAllGlobals())

it('draws all six corners, reads them out, and shows a measured 0 as 0', async () => {
  const { container } = render(<SkillsGraph eventKey="2027x" team={11} asOf={null} />)
  expect(await screen.findByRole('img')).toHaveAccessibleName(/Team 11: Scoring 80, Auto 60, Endgame 40, Defense 0, Feeding 20, Consistency 100/)
  expect(container.querySelectorAll('polygon.skills-shape')).toHaveLength(1)
  expect(screen.getByRole('row', { name: /^Defense/ })).toHaveTextContent('Defenseour scouts1st of 200.0 of 5, 4 reports')
  expect(screen.getByRole('row', { name: /^Scoring/ })).toHaveTextContent('Scoringfinal scores1st of 280')
  expect(await axeViolations(container)).toEqual([])
})

it('leaves a corner without a number open and says why, never as 0', async () => {
  const { container } = render(<SkillsGraph eventKey="2027x" team={25} asOf={null} />)
  expect(await screen.findByRole('img')).toHaveAccessibleName(/Feeding no number/)
  expect(container.querySelector('polygon.skills-shape')).toBeNull()
  expect(container.querySelectorAll('polyline.skills-shape')).toHaveLength(4)
  expect(container.querySelectorAll('.skills-gap')).toHaveLength(1)
  expect(screen.getByRole('row', { name: /Feeding.*needs 2 scouting ratings/ })).toBeInTheDocument()
})

it('lays another team over it', async () => {
  const { container } = render(<SkillsGraph eventKey="2027x" team={11} asOf={null} />)
  await userEvent.selectOptions(await screen.findByLabelText('Compare with'), '25')
  expect(screen.getByRole('img')).toHaveAccessibleName(/Team 11:.*Team 25:/)
  expect(within(screen.getByRole('table')).getByRole('columnheader', { name: 'Team 25' })).toBeInTheDocument()
  expect(container.querySelectorAll('polygon.skills-shape')).toHaveLength(1)
  expect(await axeViolations(container)).toEqual([])
})

it('asks for nothing when the member may not see team numbers', () => {
  state.allowed = false
  const api = mockApi({})
  const { container } = render(<SkillsGraph eventKey="2027x" team={11} asOf={null} />)
  expect(container).toBeEmptyDOMElement()
  expect(api.calls).toHaveLength(0)
})
