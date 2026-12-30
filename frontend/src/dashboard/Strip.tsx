// Where one robot stands among the others (Sven, 2026-12-30): a thin line per robot, lowest on the left and highest on the right,
// and a bright marker for the one in question (gold when it is ours). The number and rank beside it carry the same facts in words.

import { useOurTeam } from '../team/ours'
import { ordinal, rankOf, type OnStrip } from './ranks'

export function Strip({ all, team, other = null }: { all: OnStrip[]; team: number; other?: number | null }) {
  const ours = useOurTeam()
  const known = all.filter((x): x is { team: number; value: number } => x.value !== null)
  if (known.length < 2) return null
  const values = known.map((x) => x.value)
  const low = Math.min(...values)
  const span = Math.max(...values) - low
  const at = (v: number) => (span === 0 ? 50 : 1.5 + ((v - low) / span) * 97)
  const mark = (t: number | null) => known.find((x) => x.team === t)
  const mine = mark(team)
  const second = mark(other)
  return (
    <span className="strip" aria-hidden="true">
      <svg viewBox="0 0 100 10" preserveAspectRatio="none">
        {known.map((x) => <line key={x.team} x1={at(x.value)} x2={at(x.value)} y1="0" y2="10" />)}
      </svg>
      {second && <span className="strip-mark strip-other" style={{ left: `${at(second.value)}%` }} />}
      {mine && <span className={`strip-mark${team === ours ? ' strip-ours' : ''}`} style={{ left: `${at(mine.value)}%` }} />}
    </span>
  )
}

export function Rank({ all, team }: { all: OnStrip[]; team: number }) {
  const place = rankOf(all, team)
  return place ? <><strong>{ordinal(place.rank)}</strong> <span className="muted">of {place.of}</span></> : <span className="muted">—</span>
}
