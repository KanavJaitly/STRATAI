import { render, screen, within } from '@testing-library/react'
import { MemoryRouter } from 'react-router-dom'
import { expect, it } from 'vitest'

import type { ScheduledMatchOut } from '../api/generated'
import { SignedInAs } from '../test/auth'
import { axeViolations } from '../test/dashboard'
import { MatchGrid } from './MatchGrid'
import { ordinal, rankOf } from './ranks'
import { Rank, Strip } from './Strip'

const match = (n: number, over: Partial<ScheduledMatchOut> = {}): ScheduledMatchOut => ({ match_key: `2099x_qm${n}`, competition_level: 'qualification',
  match_number: n, set_number: 1, red_team_numbers: [11, 2, 3], blue_team_numbers: [4, 5, 6], scheduled_time: '2099-03-01T15:00:00Z',
  result: { score_red: 40, score_blue: 90, winning_alliance: 'blue' }, result_withheld_reason: null, ...over })
const show = (matches: ScheduledMatchOut[], focus: number | null) => render(<MemoryRouter><SignedInAs>
  <MatchGrid matches={matches} eventKey="2099x" focus={focus} caption="Matches" /></SignedInAs></MemoryRouter>)

it('boxes the team, gives its result in words, and names the winner without colour', async () => {
  const { container } = show([match(1), match(2, { result: null, result_withheld_reason: 'not_played' })], 11)
  const [played, waiting] = screen.getAllByRole('row').filter((r) => within(r).queryByRole('link', { name: /^Qual/ }))
  expect(played).toHaveTextContent('lost')
  expect(within(played).getByRole('cell', { name: '90 (won)' })).toHaveClass('won')
  expect(within(played).getByRole('cell', { name: '40' })).not.toHaveClass('won')
  expect(within(played).getByRole('link', { name: /^11/ })).toHaveClass('boxed', 'ours')
  expect(waiting).toHaveTextContent('not played yet')
  expect(waiting).not.toHaveTextContent('lost')
  expect(container.querySelectorAll('.boxed')).toHaveLength(2)
  expect(await axeViolations(container)).toEqual([])
})

it('never calls a disqualified team a winner or a loser, and shows a missing or a fourth robot as it is', () => {
  show([match(1, { disqualified_team_numbers: [4], blue_team_numbers: [4, 5, 6, 7], red_team_numbers: [2, 3] })], 4)
  const row = screen.getByRole('link', { name: 'Qual 1' }).closest('tr') as HTMLElement
  expect(row).toHaveTextContent('disqualified')
  expect(row.querySelector('.how')).toHaveTextContent('DQ')
  expect(within(row).getByRole('cell', { name: '6 7' })).toBeInTheDocument()
  expect(row.querySelectorAll('.grid-robot')).toHaveLength(6)
})

it('ranks the highest first, shares ties, and never ranks a missing number', () => {
  const all = [{ team: 1, value: 0 }, { team: 2, value: 5 }, { team: 3, value: 5 }, { team: 4, value: null }]
  expect([rankOf(all, 2), rankOf(all, 3), rankOf(all, 1), rankOf(all, 4)]).toEqual([{ rank: 1, of: 3 }, { rank: 1, of: 3 }, { rank: 3, of: 3 }, null])
  expect([1, 2, 3, 4, 11, 12, 13, 21, 22, 111].map(ordinal)).toEqual(['1st', '2nd', '3rd', '4th', '11th', '12th', '13th', '21st', '22nd', '111th'])
  const { container } = render(<SignedInAs><Strip all={all} team={4} /><Rank all={all} team={4} /></SignedInAs>)
  expect(container.querySelectorAll('line')).toHaveLength(3)
  expect(container.querySelector('.strip-mark')).toBeNull()
  expect(container).toHaveTextContent('—')
})
