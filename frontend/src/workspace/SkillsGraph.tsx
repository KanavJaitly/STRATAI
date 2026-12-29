// The skills graph (2026-12-29): a team's six skills as a hexagon, each corner the share of the event's other teams it
// beats, with a second team laid over it to compare. The server works out every number (workspaces/skills.py). A corner
// without a number is a hollow mark and a broken outline, never a point at 0; the table below says why.

import { useId, useState } from 'react'

import { teamSkills, type EventSkills, type SkillName, type TeamSkill } from '../auth/api'
import { useAuth } from '../auth/authState'
import { useLoad } from '../components/common'
import { PartUnavailable } from './EventParts'
import { TeamTypeLine } from './RobotTypes'

const CORNERS: { skill: SkillName; label: string }[] = [{ skill: 'scoring', label: 'Scoring' }, { skill: 'auto', label: 'Auto' },
  { skill: 'endgame', label: 'Endgame' }, { skill: 'defense', label: 'Defense' }, { skill: 'feeding', label: 'Feeding' },
  { skill: 'consistency', label: 'Consistency' }]

const SOURCE: Record<string, string> = { epa: 'Statbotics', score_rating: 'final scores', event_scores: 'scores at this event',
  own_scouts: 'our scouts', shared_scouting: 'imported scouting' }

const MISSING: Record<NonNullable<TeamSkill['missing']>, string> = { no_value: 'no number yet',
  too_few_reports: 'needs 2 scouting ratings', too_few_teams: 'too few teams to compare', not_scouted: 'not scouted yet',
  scouting_not_visible_to_you: 'needs scouting you cannot open' }

type Skills = Record<SkillName, TeamSkill>

const SIZE = 400 // wide enough for the longest label at each side
const RADIUS = 105
const MIDDLE = { x: SIZE / 2, y: 145 }
/** The point `share` of the way from the middle to corner `i`; the first corner is at the top. */
function at(i: number, share: number): [number, number] {
  const angle = (Math.PI / 3) * i - Math.PI / 2
  return [MIDDLE.x + RADIUS * share * Math.cos(angle), MIDDLE.y + RADIUS * share * Math.sin(angle)]
}
const line = (points: [number, number][]) => points.map((p) => p.map((n) => n.toFixed(1)).join(',')).join(' ')

function Shape({ skills, kind, name }: { skills: Skills; kind: 'main' | 'other'; name: string }) {
  const points = CORNERS.map(({ skill }, i) => {
    const standing = skills[skill].standing
    return standing === null ? null : at(i, standing / 100)
  })
  const whole = points.every((p) => p !== null)
  return (
    <g className={`skills-${kind}`}>
      {whole ? <polygon points={line(points as [number, number][])} className="skills-shape" />
        : points.map((p, i) => {
          const next = points[(i + 1) % 6]
          return p && next && <polyline key={CORNERS[i].skill} points={line([p, next])} className="skills-shape" />
        })}
      {points.map((p, i) => p && (
        <circle key={CORNERS[i].skill} cx={p[0]} cy={p[1]} r={4} className="skills-dot">
          <title>{`${name}, ${CORNERS[i].label}: better than ${Math.round(skills[CORNERS[i].skill].standing!)}% of teams here`}</title>
        </circle>
      ))}
    </g>
  )
}

function Hexagon({ team, skills, other }: { team: number; skills: Skills; other: { team: number; skills: Skills } | null }) {
  const read = (t: number, s: Skills) => `Team ${t}: ${CORNERS.map(({ skill, label }) => `${label} ${
    s[skill].standing === null ? 'no number' : Math.round(s[skill].standing!)}`).join(', ')}.`
  return (
    <svg viewBox={`0 0 ${SIZE} 290`} role="img" className="skills-graph"
      aria-label={`Skills from 0 to 100. ${read(team, skills)}${other ? ` ${read(other.team, other.skills)}` : ''}`}>
      {[0.25, 0.5, 0.75, 1].map((share) => (
        <polygon key={share} points={line(CORNERS.map((_, i) => at(i, share)))}
          className={share === 0.5 ? 'skills-ring skills-middle' : 'skills-ring'} />
      ))}
      {CORNERS.map(({ skill, label }, i) => {
        const [x, y] = at(i, 1)
        const [lx, ly] = at(i, 1.14)
        return (
          <g key={skill}>
            <line x1={MIDDLE.x} y1={MIDDLE.y} x2={x} y2={y} className="skills-ring" />
            {skills[skill].standing === null && <circle cx={x} cy={y} r={4} className="skills-gap" />}
            <text x={lx} y={ly + (i === 0 ? 0 : i === 3 ? 10 : 4)} className="skills-label"
              textAnchor={i % 3 === 0 ? 'middle' : i < 3 ? 'start' : 'end'}>{label}</text>
          </g>
        )
      })}
      {other && <Shape skills={other.skills} kind="other" name={`Team ${other.team}`} />}
      <Shape skills={skills} kind="main" name={`Team ${team}`} />
    </svg>
  )
}

/** What a standing rests on, in its own unit; the scores-only rating's own number means nothing to a reader. */
function basis(skill: TeamSkill, source: string | null): string | null {
  if (skill.value === null) return null
  const count = skill.n === null ? '' : `, ${skill.n} ${source === 'event_scores' ? 'matches' : 'reports'}`
  if (source === 'epa') return `${skill.value.toFixed(1)} points`
  if (source === 'own_scouts' || source === 'shared_scouting') return `${skill.value.toFixed(1)} of 5${count}`
  if (source === 'event_scores') return `${Math.round(skill.value)} of 100${count}`
  return null
}

function Cell({ skill, source }: { skill: TeamSkill; source: string | null }) {
  const from = basis(skill, source)
  return (
    <td>{skill.standing === null ? <span className="muted">{MISSING[skill.missing ?? 'no_value']}</span>
      : <strong>{Math.round(skill.standing)}</strong>}{from && <span className="skills-source">{from}</span>}</td>
  )
}

export function SkillsGraph({ eventKey, team, asOf, level = 2 }: { eventKey: string; team: number; asOf: string | null; level?: 2 | 3 }) {
  const { can } = useAuth()
  const allowed = can('team_analytics')
  const { data, error, loading, reload } = useLoad(async () => (allowed ? teamSkills(eventKey, asOf) : null), [eventKey, asOf, allowed])
  const id = useId()
  if (!allowed) return null
  const Heading = `h${level}` as const
  return (
    <section className={level === 2 ? 'card' : undefined} aria-labelledby={id}>
      <Heading id={id}>Skills</Heading>
      {error != null && <PartUnavailable what="the skills graph" error={error} retry={reload} />}
      {loading && !data && <p className="loading" role="status">Loading skills…</p>}
      <TeamTypeLine eventKey={eventKey} team={team} asOf={asOf} />
      {data && <Graph data={data} team={team} />}
    </section>
  )
}

function Graph({ data, team }: { data: EventSkills; team: number }) {
  const [chosen, setChosen] = useState<number | null>(null)
  const skillsOf = (t: number | null) => data.teams.find((x) => x.team_number === t)?.skills ?? null
  const skills = skillsOf(team)
  const compared = skillsOf(chosen)
  const other = chosen !== null && compared ? { team: chosen, skills: compared } : null
  if (!skills) return <p className="muted">This team is not on the event&apos;s match schedule, so it cannot be compared yet.</p>
  const source = Object.fromEntries(data.skills.map((s) => [s.skill, s.source]))
  return (
    <>
      <p className="small muted">Each corner is how many of the other teams at this event the team beats at that skill, out of
        100. The dashed line is the middle, 50. It compares teams here and does not predict results.</p>
      <label className="skills-compare">Compare with
        <select value={chosen ?? ''} onChange={(e) => setChosen(e.target.value ? Number(e.target.value) : null)}>
          <option value="">Nobody</option>
          {data.teams.filter((t) => t.team_number !== team).map((t) => (
            <option key={t.team_number} value={t.team_number}>Team {t.team_number}</option>
          ))}
        </select></label>
      <div className="skills-layout">
        <figure className="chart">
          {other && (
            <figcaption className="skills-key small"><span className="skills-key-main">Team {team}</span>
              <span className="skills-key-other">Team {other.team}</span></figcaption>
          )}
          <Hexagon team={team} skills={skills} other={other} />
        </figure>
        <div className="table-scroll">
          <table className="grid compact fits">
            <caption className="visually-hidden">The numbers behind the skills graph</caption>
            <thead><tr><th scope="col">Skill</th><th scope="col">Team {team}</th>{other && <th scope="col">Team {other.team}</th>}
            </tr></thead>
            <tbody>
              {CORNERS.map(({ skill, label }) => (
                <tr key={skill}>
                  <th scope="row">{label}{source[skill] && <span className="skills-source">{SOURCE[source[skill]!]}</span>}</th>
                  <Cell skill={skills[skill]} source={source[skill]} />
                  {other && <Cell skill={other.skills[skill]} source={source[skill]} />}
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      </div>
      <p className="small muted">Defense and feeding come only from scouting, never from scores. Consistency uses the whole
        alliance&apos;s scores. A hollow corner has no number yet.</p>
    </>
  )
}
