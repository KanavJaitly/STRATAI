// How often the win chances have been right at this event (2026-12-29). The server counts (ml/views/prediction_scorecard.py).

import { predictionScorecard, type PredictionScorecard } from '../auth/api'
import { useAuth } from '../auth/authState'
import { useLoad } from '../components/common'
import { matchLabel } from '../dashboard/routing'
import { PartUnavailable } from './EventParts'

const SIDE = { red: 'Red', blue: 'Blue' } as const
const percent = (part: number, whole: number) => `${Math.round((100 * part) / whole)}%`
const OUTCOME = { even: 'too close to call', no_number: 'no number', tied: 'tie' } as const

function leftOut({ left_out: { even, no_number, tied } }: PredictionScorecard): string {
  const parts = [even && `${even} too close to call`, no_number && `${no_number} without a number`, tied && `${tied} tied`]
  return parts.filter(Boolean).join(', ')
}

export function PredictionScorecardCard({ eventKey, asOf }: { eventKey: string; asOf: string | null }) {
  const { signedIn, can } = useAuth()
  const allowed = signedIn && can('match_predictions')
  const { data, error, loading, reload } = useLoad(async () => (allowed ? predictionScorecard(eventKey, asOf) : null), [eventKey, asOf, allowed])
  if (!allowed) return null
  const groups = data ? [{ name: 'Strong favorites (70% or more)', of: data.strong }, { name: 'Close calls (under 70%)', of: data.close }] : []
  const others = data ? leftOut(data) : ''
  return (
    <section className="card" aria-labelledby="scorecard-heading">
      <div className="card-head"><h2 id="scorecard-heading">How good are the predictions here?</h2>
        {data && <button type="button" className="secondary" disabled={loading} onClick={() => void reload()}>Refresh</button>}</div>
      {error != null && <PartUnavailable what="the prediction scorecard" error={error} retry={reload} />}
      {loading && !data && <p className="loading" role="status">Checking the predictions…</p>}
      {data && data.all.matches === 0 && <p className="muted">No finished match to check yet.</p>}
      {data && data.all.matches > 0 && (
        <>
          <p>StratAI picked the winner in <strong>{data.all.right} of {data.all.matches}</strong> matches ({percent(data.all.right, data.all.matches)}).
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
      {data && data.matches.length > 0 && (
        <details>
          <summary>Every match</summary>
          <div className="table-scroll">
            <table className="grid compact">
              <thead><tr><th scope="col">Match</th><th scope="col">Favorite</th><th scope="col">Winner</th><th scope="col">Right?</th></tr></thead>
              <tbody>
                {data.matches.map((m) => (
                  <tr key={m.match_key}><th scope="row">{matchLabel(m)}</th>
                    <td>{m.favorite && m.chance !== null ? `${SIDE[m.favorite]} ${Math.round(m.chance * 100)}%` : '—'}</td>
                    <td>{m.winner ? SIDE[m.winner] : 'Tie'}</td>
                    <td>{m.left_out ? OUTCOME[m.left_out] : m.right ? 'Yes' : 'No'}</td></tr>
                ))}
              </tbody>
            </table>
          </div>
          <p className="small muted">Each chance uses only what was known before that match&apos;s scheduled time. If results loaded late
            during the event, the page may have shown a slightly different number then.</p>
        </details>
      )}
    </section>
  )
}
