// What type of robot each team seems to be (2026-12-29), from our own scouting. The server decides (workspaces/robot_types.py);
// this only words it. A robot we have not watched enough has no type, and says so.

import { robotTypes, type RobotType, type TeamType } from '../auth/api'
import { useAuth } from '../auth/authState'
import { useLoad } from '../components/common'
import { TeamChip } from '../dashboard/common'
import { ValidationBadge } from '../dashboard/display'
import { PartUnavailable } from './EventParts'

const NAME: Record<RobotType, string> = { scorer: 'Scorer', auto: 'Auto specialist', climber: 'Climber', defender: 'Defender',
  feeder: 'Feeder', all_round: 'All-round', developing: 'Still developing' }
const MEANING: Record<RobotType, string> = { scorer: 'scoring is its best skill', auto: 'auto is its best skill',
  climber: 'the endgame is its best skill', defender: 'defends in at least half its matches',
  feeder: 'feeds partners in at least half its matches', all_round: 'good at scoring, auto and endgame',
  developing: 'below the middle at scoring, auto and endgame' }

function useTypes(eventKey: string, asOf: string | null) {
  const allowed = useAuth().can('scouting_view')
  return useLoad(async () => (allowed ? robotTypes(eventKey, asOf) : null), [eventKey, asOf, allowed])
}

function why(team: TeamType, needed: number): string {
  const matches = (n: number) => `${n} of ${team.matches_watched} matches we watched`
  if (team.missing === 'too_few_matches') return `we have watched ${team.matches_watched} of its matches; it takes ${needed}`
  if (team.missing) return 'scoring, auto or endgame has no number yet'
  if (team.type === 'defender') return `defended in ${matches(team.matches_defended)}`
  if (team.type === 'feeder') return `fed partners in ${matches(team.matches_fed)}`
  return `${MEANING[team.type!]}, from ${team.matches_watched} matches we watched`
}

/** One line for a team's own page. Nothing at all for members who may not see scouting. */
export function TeamTypeLine({ eventKey, team, asOf }: { eventKey: string; team: number; asOf: string | null }) {
  const { data, error, reload } = useTypes(eventKey, asOf)
  if (error != null) return <PartUnavailable what="the robot type" error={error} retry={reload} />
  const found = data?.teams.find((t) => t.team_number === team)
  if (!data || !found) return null
  return (
    <p>Robot type: {found.type ? <strong>{found.sure ? '' : 'probably '}{NAME[found.type].toLowerCase()}</strong>
      : <span className="muted">not known yet</span>} <span className="small muted">({why(found, data.min_matches)})</span></p>
  )
}

export function RobotTypes({ eventKey, asOf }: { eventKey: string; asOf: string | null }) {
  const { data, error, loading, reload } = useTypes(eventKey, asOf)
  const unknown = data?.teams.filter((t) => !t.type) ?? []
  return (
    <section className="card" aria-labelledby="robot-types-heading">
      <div className="card-head"><h2 id="robot-types-heading">Robot types</h2>
        <ValidationBadge validation={{ status: 'not_validated' }} compact /></div>
      <p className="small muted">A guess at what each robot is, from our scouting reports. Defenders and feeders are found
        from scouting only, never from scores. It changes no rating or prediction. A ? means the call was close.</p>
      {error != null && <PartUnavailable what="the robot types" error={error} retry={reload} />}
      {loading && !data && <p className="loading" role="status">Loading robot types…</p>}
      {data && unknown.length === data.teams.length && (
        <p>No robot has a type yet. Each one needs scouting reports from at least {data.min_matches} matches.</p>
      )}
      {data && unknown.length < data.teams.length && (
        <div className="table-scroll">
          <table className="grid compact fits">
            <caption className="visually-hidden">Robot types at this event</caption>
            <thead><tr><th scope="col">Type</th><th scope="col">Teams</th><th scope="col">Matches won</th></tr></thead>
            <tbody>
              {data.types.filter((t) => t.teams > 0).map((t) => (
                <tr key={t.type}>
                  <th scope="row">{NAME[t.type]}<span className="skills-source">{MEANING[t.type]}</span></th>
                  <td><span className="chips">{data.teams.filter((x) => x.type === t.type).map((x) => (
                    <span key={x.team_number}><TeamChip team={x.team_number} eventKey={eventKey} />
                      {!x.sure && <abbr title="a close call, or few matches watched">?</abbr>}</span>))}</span></td>
                  <td>{t.matches_played === 0 ? <span className="muted">none played</span>
                    : `${Math.round((100 * t.matches_won) / t.matches_played)}%`}
                    {t.matches_played > 0 && <span className="skills-source">{t.matches_won} of {t.matches_played}</span>}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
      {data && unknown.length > 0 && unknown.length < data.teams.length && (
        <p className="small">Not known yet, watch these more: {unknown.map((t) => t.team_number).join(', ')}.</p>
      )}
      {data && <p className="small muted">Matches won belong to the whole alliance, so a type&apos;s share says how its
        alliances did, not what one robot did. With few teams of a type it says very little.</p>}
    </section>
  )
}
