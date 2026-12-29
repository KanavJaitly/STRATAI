// Who our scouts still need to watch before our next matches (2026-12-29). The server decides (workspaces/scouting_coverage.py).

import { scoutingCoverage, type CoverageRobot } from '../auth/api'
import { LoadState, useLoad } from '../components/common'
import { TeamChip } from '../dashboard/common'
import { matchLabel } from '../dashboard/routing'

const list = (words: string[]) => words.join(' and ')

export function ScoutingCoverageCard({ eventKey }: { eventKey: string }) {
  const { data, error, loading, reload } = useLoad(() => scoutingCoverage(eventKey), [eventKey])
  const label = (key: string) => {
    const match = data?.matches.find((m) => m.match_key === key)
    return match ? matchLabel(match) : key
  }
  const watch = data?.robots.filter((r) => r.watch) ?? []
  const seen = data?.robots.filter((r) => !r.watch && r.short_of.length > 0) ?? []
  const where = (r: CoverageRobot) => r.watch_in.length === 0 ? <span className="muted">no match left before ours</span>
    : <>{r.watch_in.slice(0, 3).map(label).join(', ')}{r.watch_in.length > 3 && ` and ${r.watch_in.length - 3} more`}</>
  return (
    <section className="card" aria-labelledby="coverage-heading">
      <div className="card-head"><h2 id="coverage-heading">Robots to watch next</h2>
        {data && <button type="button" className="secondary" disabled={loading} onClick={() => void reload()}>Refresh</button>}</div>
      <p className="small muted">Robots in our next {data?.next_matches ?? 'few'} matches that still need defense or feeding ratings.
        StratAI needs {data?.ratings_needed ?? 'some'} ratings of each before it can suggest who defends or feeds.</p>
      <LoadState loading={loading && !data} error={error} />
      {data && data.robots.length === 0 && <p className="muted">Team {data.team_number} has no matches left to play in this event&apos;s schedule.</p>}
      {data && data.robots.length > 0 && watch.length === 0 && <p>Our scouts have enough on every robot in our next matches.</p>}
      {watch.length > 0 && (
        <div className="table-scroll">
          <table className="grid compact fits">
            <caption className="visually-hidden">Robots our scouts still need to watch</caption>
            <thead><tr><th scope="col">Team</th><th scope="col">Needs</th><th scope="col">Watch in</th><th scope="col">Our match</th></tr></thead>
            <tbody>
              {watch.map((r) => (
                <tr key={r.team_number}>
                  <th scope="row"><TeamChip team={r.team_number} eventKey={eventKey} />
                    <span className="skills-source">{r.team_number === data!.team_number ? 'us' : r.with_us ? 'with us' : 'against us'}</span></th>
                  <td>{list(r.short_of)}<span className="skills-source">seen in {r.matches_watched} match{r.matches_watched === 1 ? '' : 'es'}</span></td>
                  <td>{where(r)}</td>
                  <td>{label(r.our_match)}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
      {seen.length > 0 && (
        <p className="small muted">Already watched {data!.matches_needed} times or more, but scouts rarely saw them do this. Watch them again only if you have a scout to spare:{' '}
          {seen.map((r) => `${r.team_number} (${list(r.short_of)})`).join(', ')}.</p>
      )}
    </section>
  )
}
