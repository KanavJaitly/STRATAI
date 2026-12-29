import type { TeamScoutingSummary } from '../auth/api'

/** The median of the scouts' defense or feeding ratings with their agreement, or that there are too few of them. */
export function Rating({ of: profile, what }: { of: TeamScoutingSummary['profile']; what: 'defense' | 'feeding' }) {
  const score = profile[`${what}_score`]
  const agreement = profile[`${what}_agreement`]
  const count = profile[`${what}_observation_count`]
  if (profile[`${what}_insufficient_data`] || score === null) {
    return <span className="muted">insufficient ({count} rating{count === 1 ? '' : 's'})</span>
  }
  return <>{score.toFixed(1)} <span className="muted small">· agreement {agreement === null ? '—'
    : `${Math.round(agreement * 100)}%`} · {count} ratings</span></>
}
