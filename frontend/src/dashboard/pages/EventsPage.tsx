import { useEffect, useMemo, useState } from 'react'
import { Link, useSearchParams } from 'react-router-dom'

import { dashboardApi } from '../../api/dashboard'
import type { EventOut } from '../../api/generated'
import { useResource } from '../../components/useResource'
import { SUPPORTED_SEASONS } from '../../lib/format'
import { useTeamEvents } from '../../team/teamEvents'
import { PageHeader } from '../common'
import { ResourceView } from '../display'
import { dateRangeText } from '../labels'
import { currentSeason } from '../routing'

type SortKey = 'start_date' | 'name'

const FIRST = 25 // a season has over 200 events: the search finds the rest, or "Show all"

function location(event: EventOut): string {
  return [event.city, event.state_province, event.country].filter(Boolean).join(', ')
}

const OUR_STATUS: Record<string, string> = { happening: 'Happening now', upcoming: 'Coming up', past: 'Finished' }

/** P8-M2 (a): every event of a season (GET /events), searchable and sortable; the season is in the URL.
 *
 * Without a season in the URL the page opens on the current year; if that year has no events yet (early January,
 * before the new season's events exist), it moves once to the previous year, so it never opens on an empty season.
 * A season named in the URL is always shown as asked. */
export function EventsPage() {
  const [params, setParams] = useSearchParams()
  const chosen = Number(params.get('season')) || null
  const season = chosen ?? currentSeason()
  const [search, setSearch] = useState('')
  const [sort, setSort] = useState<SortKey>('start_date')
  const [all, setAll] = useState(false)
  const events = useResource((signal) => dashboardApi.events(season, signal), `events:${season}`)

  // No season asked for, and the current year has no events: show the previous year instead (once, in the URL).
  const currentYearEmpty = chosen === null && events.data !== null && events.data.events.length === 0
  useEffect(() => {
    if (currentYearEmpty) setParams({ season: String(season - 1) }, { replace: true })
  }, [currentYearEmpty, season, setParams])

  const [today] = useState(() => new Date().toLocaleDateString('en-CA'))
  const found = useMemo(() => {
    const needle = search.trim().toLowerCase()
    const list = (events.data?.events ?? []).filter((e) => !needle
      || [e.event_key, e.name ?? '', location(e)].some((field) => field.toLowerCase().includes(needle)))
    // By date: what is on now or still ahead first, then the finished ones. (A date without an end is one day long.)
    const over = (e: EventOut) => (sort === 'start_date' && (e.end_date ?? e.start_date ?? today) < today ? 1 : 0)
    return [...list].sort((a, b) => over(a) - over(b) || String(a[sort] ?? '').localeCompare(String(b[sort] ?? '')) || a.event_key.localeCompare(b.event_key))
  }, [events.data, search, sort, today])
  const shown = all ? found : found.slice(0, FIRST)
  const places = found.some((e) => location(e)) // no empty column when no event has a place

  const teamEvents = useTeamEvents()
  const ours = new Set(teamEvents.team_events.map((e) => e.event_key))
  return (
    <>
      <PageHeader title="Events" subtitle="Pick an event to see its rankings, matches and predictions." />
      {teamEvents.team_events.length > 0 && (
        <section className="card" aria-labelledby="our-events-heading">
          <h2 id="our-events-heading">Our events</h2>
          <ul className="our-events-list">
            {teamEvents.team_events.map((e) => (
              <li key={e.event_key} className={e.status === 'happening' ? 'is-current' : undefined}>
                <Link to={`/events/${encodeURIComponent(e.event_key)}`}>{e.name ?? e.event_key}</Link>
                <span className="small muted">{[dateRangeText(e.start_date, e.end_date), e.status && OUR_STATUS[e.status]]
                  .filter(Boolean).join(' · ')}</span>
              </li>
            ))}
          </ul>
        </section>
      )}
      <section className="card" aria-labelledby="events-heading">
        <div className="card-head">
          <h2 id="events-heading">All {season} events</h2>
          <label className="inline">Season
            <select value={season} onChange={(e) => { setAll(false); setParams({ season: e.target.value }) }}>
              {[...new Set<number>([...SUPPORTED_SEASONS, season])].sort((a, b) => b - a).map((s) => <option key={s} value={s}>{s}</option>)}
            </select>
          </label>
        </div>
        <ResourceView resource={events} what="events">
          {(data) => data.events.length === 0
            ? <p className="empty">StratAI has no events for {season}. Choose another season.</p> : (
              <>
                <div className="toolbar">
                  <label className="inline grow"><span className="visually-hidden">Search</span>
                    <input type="search" value={search} onChange={(e) => setSearch(e.target.value)} placeholder="Search by name, code or place" />
                  </label>
                  <label className="inline">Sort by
                    <select value={sort} onChange={(e) => setSort(e.target.value as SortKey)}>
                      <option value="start_date">Date</option>
                      <option value="name">Name</option>
                    </select>
                  </label>
                </div>
                {found.length === 0 ? <p className="empty">No event matches “{search}”.</p> : (
                  <div className="table-scroll stack-on-phone">
                    <table className="grid">
                      <caption className="visually-hidden">Events in {season}, {shown.length} shown</caption>
                      <thead><tr><th scope="col">Event</th><th scope="col">Dates</th>{places && <th scope="col">Location</th>}</tr></thead>
                      <tbody>
                        {shown.map((e) => (
                          <tr key={e.event_key} className={ours.has(e.event_key) ? 'row-ours' : undefined}>
                            <th scope="row"><Link to={`/events/${encodeURIComponent(e.event_key)}`}>{e.name ?? e.event_key}</Link></th>
                            <td className="nowrap">{dateRangeText(e.start_date, e.end_date) ?? <span className="muted">date not set</span>}</td>
                            {places && <td>{location(e)}</td>}
                          </tr>
                        ))}
                      </tbody>
                    </table>
                  </div>
                )}
                {found.length > shown.length && <button type="button" className="secondary" onClick={() => setAll(true)}>
                  Show all {found.length} events</button>}
              </>
            )}
        </ResourceView>
      </section>
    </>
  )
}
