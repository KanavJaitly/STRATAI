// A team's events this season, on its team page: where it has played and how it did there, each linking to that event's
// team page. Results are counted from the stored matches by the same rules as the page's own history.

import { Link } from 'react-router-dom'

import type { TeamSeason } from '../api/managerTypes'
import { Absent } from './display'
import { formatNumber } from './labels'

type SeasonEvent = TeamSeason['events'][number]

function record(event: SeasonEvent) {
  const r = event.results
  if (!r) return <Absent reason="no results yet" />
  const extra = [r.disqualified > 0 && `${r.disqualified} DQ`,
    r.no_winner > 0 && `${r.no_winner} no winner`].filter(Boolean).join(', ')
  return <>{r.wins}-{r.losses}-{r.ties}{extra && <div className="muted small">{extra}</div>}</>
}

export function TeamSeasonView({ data, eventKey }: { data: TeamSeason; eventKey: string }) {
  const others = data.events.some((e) => e.event_key !== eventKey)
  return (
    <section className="card" aria-labelledby="season-heading">
      <h2 id="season-heading">Events in {data.season}</h2>
      {!others ? <p className="empty">No other {data.season} event with a match schedule yet.</p> : (
        <>
          <div className="table-scroll">
            <table className="grid compact fits">
              <caption className="visually-hidden">Team {data.team.team_number}&apos;s events in {data.season}</caption>
              <thead><tr><th scope="col">Event</th><th scope="col">W-L-T</th><th scope="col">Avg score</th></tr></thead>
              <tbody>
                {data.events.map((e) => (
                  <tr key={e.event_key}>
                    <th scope="row">{e.event_key === eventKey ? <>{e.name} <span className="muted small">this event</span></>
                      : <Link to={`/events/${encodeURIComponent(e.event_key)}/teams/${data.team.team_number}`}>{e.name}</Link>}
                      {e.start_date && <div className="muted small">{e.start_date}</div>}</th>
                    <td>{record(e)}</td>
                    <td>{typeof e.results?.average_score === 'number' ? formatNumber(e.results.average_score, 1) : <Absent />}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
          <p className="small muted">Won-lost-tied, playoff matches included; DQ (disqualified) matches are not in the record. The score is the whole alliance&apos;s, not
            this robot&apos;s alone. An event appears once its match schedule is loaded.</p>
        </>
      )}
    </section>
  )
}
