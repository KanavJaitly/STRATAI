import { describe, expect, it } from 'vitest'

import { missingText, plainReason } from './draftText'

// Sentences as workspaces/draft_fb2.py writes them.
const SERVED = [
  'Projected alliance score 118.3 with teams 11, 1676 (no fouls; not validated).',
  'Estimated contribution 51.8 pts: auto 6.7, teleop 30.7, endgame 14.4.',
  'Fills 4.2 of a 9.6-pt endgame gap.',
  'Reliability 75.0, consistency 47.1 (n = 12): counted at 0.65×.',
  'Defense 3.5/5 from 6 observations (descriptive; it does not change the ranking).',
  'Ranked in the lower half, but its estimated contribution is 9 of 30 at this event; qualification rank also reflects partners, schedule and ranking points.',
  'May decline (projected captain of alliance 5).',
]

describe('live alliance reasons in plain words', () => {
  it.each(SERVED)('rewords "%s" and keeps every number', (served) => {
    const plain = plainReason(served)
    expect(plain).not.toBe(served)
    const numbers = (text: string) => (text.match(/\d+(\.\d+)?/g) ?? []).sort()
    // the scale of each rating ("out of 100") may be added; no served number may be lost or changed
    for (const n of numbers(served)) expect(numbers(plain)).toContain(n)
  })

  it('shows an unknown sentence and an unknown missing item exactly as served', () => {
    expect(plainReason('A new reason 7.')).toBe('A new reason 7.')
    expect(missingText('new_code: detail')).toBe('new_code: detail')
    expect(missingText('rankings_not_final: anything')).toMatch(/final qualification rankings/)
  })
})
