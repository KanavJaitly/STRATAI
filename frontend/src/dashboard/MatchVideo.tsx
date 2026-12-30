// What frcscout.app measured from match video (2026-12-29), on its own and credited: its numbers are estimates by other
// software and enter no StratAI rating or prediction (data/match_video.py). Not shown when it has nothing on the team.

import { API_BASE } from '../api/client'
import type { MatchVideoResponse, VideoZones } from '../api/generated'
import { requestJson } from '../api/http'
import { useLoad } from '../components/hooks'
import { Rank, Strip } from './Strip'

type Averaged = 'defending_seconds' | 'defended_seconds' | 'distance_m' | 'top_speed_m_s'

const FEET = 3.28084
const seconds = (v: number) => `${v.toFixed(1)} s`
const share = (v: number) => `${Math.round(v * 100)}%`

const MEASURED: { key: Averaged; label: string; show: (v: number) => string }[] = [
  { key: 'defending_seconds', label: 'Defending up close', show: seconds },
  { key: 'defended_seconds', label: 'Being defended', show: seconds },
  { key: 'distance_m', label: 'Distance driven', show: (v) => `${Math.round(v * FEET)} ft` },
  { key: 'top_speed_m_s', label: 'Top speed', show: (v) => `${(v * FEET).toFixed(1)} ft/s` }]

export function MatchVideo({ eventKey, team }: { eventKey: string; team: number }) {
  // An extra from outside: when it cannot be read, the page is complete without it.
  const { data } = useLoad(() => requestJson<MatchVideoResponse>(
    `${API_BASE}/teams/${team}/events/${encodeURIComponent(eventKey)}/match-video`, { method: 'GET' }), [eventKey, team])
  const stats = data?.at_event ?? data?.season
  if (!data || !stats) return null
  return (
    <section className="card" aria-labelledby="video-heading">
      <h2 id="video-heading">Measured from match video</h2>
      <p className="small muted">By <a href="https://frcscout.app/" target="_blank" rel="noopener">FRC Vision Scout</a>, another
        project&apos;s software watching the match videos. Its estimates are not part of StratAI&apos;s ratings or predictions.</p>
      <p>{data.at_event ? 'At this event' : <>Not measured at this event. <strong>Whole {eventKey.slice(0, 4)} season</strong></>}, average
        per match over {stats.matches} match{stats.matches === 1 ? '' : 'es'}:</p>
      <div className="table-scroll">
        <table className="grid compact fits strips">
          <caption className="visually-hidden">Measured numbers against the other teams at this event</caption>
          <thead><tr><th scope="col">Per match</th><th scope="col" className="strip-cell">Against the teams here</th>
            <th scope="col">Team {team}</th><th scope="col">Rank, most first</th></tr></thead>
          <tbody>
            {MEASURED.map(({ key, label, show }) => {
              const all = data.peers.map((p) => ({ team: p.team_number, value: p[key] }))
              return stats[key] !== null && (
                <tr key={key}><th scope="row">{label}</th><td className="strip-cell"><Strip all={all} team={team} /></td>
                  <td><strong>{show(stats[key])}</strong>{data.at_event && data.event_averages && data.event_averages[key] !== null
                    && <span className="skills-source">average {show(data.event_averages[key])}</span>}</td>
                  <td className="rank-cell"><Rank all={all} team={team} /></td></tr>
              )
            })}
          </tbody>
        </table>
      </div>
      {data.zones.length > 0 && <Zones zones={data.zones} team={team} />}
      <p className="small muted">Defending means within 5 ft of an opponent in the opponents&apos; zone; blocking in the middle is not
        counted. Top speed leaves out the fastest 5% of the match. The robot was on camera {share(stats.seen_share)} of the
        time and the rest is estimated.{stats.doubtful_matches > 0 && ` In ${stats.doubtful_matches} of ${stats.matches} matches the software was not sure which robot was which.`}</p>
    </section>
  )
}

const PARTS = [{ key: 'own_zone_share', name: 'Own zone', tone: 'own' }, { key: 'middle_share', name: 'Middle', tone: 'middle' },
  { key: 'opponent_zone_share', name: "Opponents' zone", tone: 'opponent' }] as const

/** Where the robot spent its matches, one bar per event, with the average robot last. */
function Zones({ zones, team }: { zones: VideoZones[]; team: number }) {
  return (
    <>
      <h3>Time in each zone</h3>
      <p className="zone-key small" aria-hidden="true">{PARTS.map((p) => <span key={p.key} className={`zone-${p.tone}`}>{p.name}</span>)}</p>
      <ul className="zones" aria-label={`Where team ${team} spent its matches`}>
        {zones.map((z) => (
          <li key={z.event_key ?? 'average'} className={z.event_key ? undefined : 'zones-average'}>
            <span>{z.event_key ? z.event_name ?? z.event_key : 'Average robot here'}</span>
            <span className="visually-hidden">{PARTS.map((p) => `${p.name.toLowerCase()} ${share(z[p.key])}`).join(', ')}</span>
            <span className="zone-bar" aria-hidden="true">{PARTS.map((p) => (
              <span key={p.key} className={`zone-${p.tone}`} style={{ flexGrow: z[p.key] }}>{z[p.key] >= 0.1 && share(z[p.key])}</span>))}</span>
          </li>
        ))}
      </ul>
    </>
  )
}
