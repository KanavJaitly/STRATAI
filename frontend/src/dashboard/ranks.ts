// Ranks among a list of teams, in words (used beside each Strip).

export interface OnStrip { team: number; value: number | null }

export function ordinal(n: number): string {
  const teen = n % 100 >= 11 && n % 100 <= 13
  return `${n}${teen ? 'th' : ({ 1: 'st', 2: 'nd', 3: 'rd' } as Record<number, string>)[n % 10] ?? 'th'}`
}

/** 1 for the highest value; equal values share a rank. Null when the team has no value. */
export function rankOf(all: OnStrip[], team: number): { rank: number; of: number } | null {
  const known = all.filter((x) => x.value !== null)
  const mine = known.find((x) => x.team === team)?.value
  if (mine == null) return null
  return { rank: 1 + known.filter((x) => x.value! > mine).length, of: known.length }
}
