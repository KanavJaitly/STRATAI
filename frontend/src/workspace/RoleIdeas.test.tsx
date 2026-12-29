import { render, screen } from '@testing-library/react'
import { MemoryRouter } from 'react-router-dom'
import { afterEach, beforeEach, expect, it, vi } from 'vitest'

import type { RoleIdea } from '../auth/api'
import { axeViolations } from '../test/dashboard'
import { mockApi } from '../test/mockApi'
import { RoleIdeas } from './RoleIdeas'

const state = vi.hoisted(() => ({ allowed: true }))
vi.mock('../auth/authState', () => ({ useAuth: () => ({ can: () => state.allowed }) }))

const none = (role: RoleIdea['role'], missing: RoleIdea['missing'], watch_more: number[] = []): RoleIdea =>
  ({ role, missing, watch_more, team_number: null, target_team_number: null, rating: null, reports: null })
const idea = (role: RoleIdea['role'], team_number: number, target_team_number: number): RoleIdea =>
  ({ role, team_number, target_team_number, rating: 4, reports: 3, missing: null, watch_more: [] })
const answer = (...ideas: RoleIdea[]) => mockApi({ 'GET /workspace/role-ideas':
  { match_key: '2027x_qm1', event_key: '2027x', side: 'red', as_of: '2027-03-01T00:00:00Z', validation_status: 'not_validated', min_rating: 3, ideas } })
const page = () => render(<MemoryRouter><RoleIdeas matchKey="2027x_qm1" side="red" /></MemoryRouter>)

beforeEach(() => { state.allowed = true })
afterEach(() => vi.unstubAllGlobals())

it('names the robot, whom it defends or feeds, and what the idea rests on, with no odds', async () => {
  answer(idea('defense', 11, 254), idea('feeding', 25, 41))
  const { container } = page()
  expect((await screen.findByText('Defense:')).closest('li')).toHaveTextContent(/have 11 defend 254, their best scorer.*rated 11's defense 4 out of 5, from 3 reports/)
  expect(screen.getByText('Feeding:').closest('li')).toHaveTextContent(/have 25 feed 41, our best scorer/)
  expect(screen.getByText(/leaves only one robot scoring/)).toBeInTheDocument()
  expect(container).not.toHaveTextContent('%')
  expect(await axeViolations(container)).toEqual([])
})

it('says why there is no idea and who to watch', async () => {
  answer(none('defense', 'not_enough_scouting', [25, 41]), none('feeding', 'nobody_rated_high_enough'))
  page()
  expect(await screen.findByText(/at least two scouts' ratings of a robot's defense first. Watch 25, 41/)).toBeInTheDocument()
  expect(screen.getByText(/rated none of these robots 3 or higher at feeding/)).toBeInTheDocument()
})

it('asks for nothing when the member may not see scouting', () => {
  state.allowed = false
  const api = mockApi({})
  expect(page().container).toBeEmptyDOMElement()
  expect(api.calls).toHaveLength(0)
})
