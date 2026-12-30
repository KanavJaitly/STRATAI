// How often the win chances have been right at this event (2026-12-29). The server counts (ml/views/prediction_scorecard.py).

import type { PredictionScorecard } from '../auth/api'
import { PartUnavailable } from './EventParts'

const percent = (part: number, whole: number) => `${Math.round((100 * part) / whole)}%`

function leftOut({ left_out: { even, no_number, tied } }: PredictionScorecard): string {
  const parts = [even && `${even} too close to call`, no_number && `${no_number} without a number`, tied && `${tied} tied`]
  return parts.filter(Boolean).join(', ')
}

export function PredictionScorecardCard({ data, error, retry }: { data: PredictionScorecard | null; error: unknown; retry: () => Promise<void> }) {
  if (!data && error == null) return null
  const groups = data ? [{ name: 'Strong favorites (70% or more)', of: data.strong }, { name: 'Close calls (under 70%)', of: data.close }] : []
  const others = data ? leftOut(data) : ''
  return (
    <section className="card" aria-labelledby="scorecard-heading">
      <div className="card-head"><h2 id="scorecard-heading">How good are the predictions here?</h2></div>
      {error != null && <PartUnavailable what="the prediction scorecard" error={error} retry={retry} />}
      {data && data.all.matches === 0 && <p className="muted">No finished match to check yet.</p>}
      {data && data.all.matches > 0 && (
        <>
          <p className="lead-fact">StratAI picked the winner in <strong>{data.all.right} of {data.all.matches}</strong> matches ({percent(data.all.right, data.all.matches)}).
            Its own chances said to expect about {Math.round(data.all.expected_right)}.</p>
          {!data.enough_to_judge && <p className="notice notice-info">That is too few matches to judge by: wait for at least {data.min_to_judge}.</p>}
          <ul>
            {groups.filter((g) => g.of.matches > 0).map((g) => (
              <li key={g.name}>{g.name}: {g.of.right} of {g.of.matches} right, about {Math.round(g.of.expected_right)} expected</li>
            ))}
          </ul>
        </>
      )}
      {others && <p className="small muted">Not counted: {others}.</p>}
      {data?.tuned_on_this_season && <p className="small muted">StratAI was set up using this season&apos;s matches, so it looks better here than it would on a new game.</p>}
    </section>
  )
}
