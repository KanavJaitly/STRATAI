// Where one robot stands among the others (Sven, 2026-12-30): a line from the lowest team to the highest, thick where the middle
// half of the teams are, and a diamond for the robot in question (gold when it is ours). The number and rank beside it say the
// same in words.

import { useOurTeam } from '../team/ours'
import { ordinal, quartiles, rankOf, type OnRange } from './ranks'

export function RangeLine({ all, team, other = null }: { all: OnRange[]; team: number; other?: number | null }) {
  const ours = useOurTeam()
  const known = all.filter((x): x is { team: number; value: number } => x.value !== null)
  if (known.length < 4) return null
  const values = known.map((x) => x.value).sort((x, y) => x - y)
  const span = values[values.length - 1] - values[0]
  const at = (v: number) => (span === 0 ? 50 : ((v - values[0]) / span) * 100)
  const [low, high] = quartiles(values)
  const mark = (t: number | null) => known.find((x) => x.team === t)
  const mine = mark(team)
  const second = mark(other)
  return (
    <span className="among-line" aria-hidden="true">
      <span className="among-middle" style={{ left: `${at(low)}%`, width: `${at(high) - at(low)}%` }} />
      {second && <span className="among-mark among-other" style={{ left: `${at(second.value)}%` }} />}
      {mine && <span className={`among-mark${team === ours ? ' among-ours' : ''}`} style={{ left: `${at(mine.value)}%` }} />}
    </span>
  )
}

export function Rank({ all, team }: { all: OnRange[]; team: number }) {
  const place = rankOf(all, team)
  return place ? <><strong>{ordinal(place.rank)}</strong> <span className="muted">of {place.of}</span></> : <span className="muted">—</span>
}
