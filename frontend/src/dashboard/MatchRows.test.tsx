import { render, screen, within } from '@testing-library/react'
import { MemoryRouter } from 'react-router-dom'
import { expect, it } from 'vitest'

import type { ScheduledMatchOut } from '../api/generated'
import { SignedInAs } from '../test/auth'
import { axeViolations } from '../test/dashboard'
import { MatchRows } from './MatchRows'
import { ordinal, quartiles, rankOf } from './ranks'
import { RangeLine, Rank } from './RangeLine'

const match = (n: number, over: Partial<ScheduledMatchOut> = {}): ScheduledMatchOut => ({ match_key: `2099x_qm${n}`, competition_level: 'qualification',
  match_number: n, set_number: 1, red_team_numbers: [11, 2, 3], blue_team_numbers: [4, 5, 6], scheduled_time: '2099-03-01T15:00:00Z',
  result: { score_red: 40, score_blue: 90, winning_alliance: 'blue' }, result_withheld_reason: null, ...over })
const show = (matches: ScheduledMatchOut[], focus: number | null) => render(<MemoryRouter><SignedInAs>
  <MatchRows matches={matches} eventKey="2099x" focus={focus} caption="Matches" /></SignedInAs></MemoryRouter>)

it('leans toward the winner by the size of the win, and says both in words', async () => {
  const { container } = show([match(1), match(2, { result: { score_red: 65, score_blue: 40, winning_alliance: 'red' } }),
    match(3, { result: null, result_withheld_reason: 'not_played' }), match(4, { result: { score_red: 7, score_blue: 7, winning_alliance: 'tie' } })], 11)
  const row = (n: number) => screen.getByRole('link', { name: `Qual ${n}` }).closest('tr') as HTMLElement
  expect(row(1)).toHaveTextContent('Lost')
  expect(row(1)).toHaveTextContent('40 to 90, blue won')
  expect(row(1).querySelector('.lean-blue')).toHaveStyle({ width: '50%' }) // the biggest win reaches the edge
  expect(row(2)).toHaveTextContent('Won')
  expect(row(2).querySelector('.lean-red')).toHaveStyle({ width: '25%' }) // half as big, half as long
  expect(row(3)).toHaveTextContent('not played yet')
  expect(row(3)).not.toHaveTextContent('Lost')
  expect(row(4)).toHaveTextContent('7 to 7, tied')
  expect(row(4).querySelector('.lean-red, .lean-blue')).toBeNull()
  expect(within(row(1)).getByRole('link', { name: '11' })).toHaveClass('chip-ours')
  expect(await axeViolations(container)).toEqual([])
})

it('never calls a disqualified team a winner or a loser, and shows every robot it was given', () => {
  show([match(1, { disqualified_team_numbers: [4], blue_team_numbers: [4, 5, 6, 7], red_team_numbers: [2, 3] })], 4)
  const row = screen.getByRole('link', { name: 'Qual 1' }).closest('tr') as HTMLElement
  expect(row.querySelector('.face-when')).toHaveTextContent('Disqualified')
  expect(row.querySelector('s')).toHaveTextContent('4 (disqualified)')
  expect(row.querySelectorAll('.chip')).toHaveLength(6)
})

it('ranks the highest first, shares ties, and never ranks a missing number', () => {
  const all = [{ team: 1, value: 0 }, { team: 2, value: 5 }, { team: 3, value: 5 }, { team: 4, value: null }]
  expect([rankOf(all, 2), rankOf(all, 3), rankOf(all, 1), rankOf(all, 4)]).toEqual([{ rank: 1, of: 3 }, { rank: 1, of: 3 }, { rank: 3, of: 3 }, null])
  expect([1, 2, 3, 4, 11, 12, 13, 21, 22, 111].map(ordinal)).toEqual(['1st', '2nd', '3rd', '4th', '11th', '12th', '13th', '21st', '22nd', '111th'])
  expect(quartiles([0, 1, 2, 3, 4])).toEqual([1, 3])
  const five = [...all, { team: 5, value: 10 }]
  const { container } = render(<SignedInAs><RangeLine all={five} team={4} /><Rank all={five} team={4} /></SignedInAs>)
  expect(container.querySelector('.among-middle')).toBeInTheDocument()
  expect(container.querySelector('.among-mark')).toBeNull() // no number, no mark
  expect(container).toHaveTextContent('—')
})
