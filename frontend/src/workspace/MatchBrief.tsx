// The one-page match brief (Sven, 2026-12-30): what a coach needs in the minute before a match. Who to stop, who on our side
// scores most, what every robot is good at, who could defend or feed, the plan we saved and what our scouts wrote.
// Every number is served (teamSkills, roleIdeas, savedPlans, the notebook); this file only arranges them.

import { Fragment } from 'react'

import type { Side } from '../api/dashboard'
import { savedPlans, teamSkills, type EventSkills, type TeamSkill } from '../auth/api'
import { useAuth } from '../auth/authState'
import { PageLink } from '../auth/guards'
import { useLoad, When } from '../components/common'
import { teamPath } from '../dashboard/routing'
import { COMPONENTS, roleText } from '../dashboard/strategyModel'
import { OursMark } from '../team/OursMark'
import { ourRowClass, useOurTeam } from '../team/ours'
import { PartUnavailable } from './EventParts'
import { RoleIdeas } from './RoleIdeas'
import { bestScorer, MISSING, SKILLS } from './skillWords'
import { MatchNotebook } from './TeamNotebook'

export interface BriefMatch { matchKey: string; eventKey: string; red: number[]; blue: number[]; side: Side
  /** The moment the brief describes: null is now; a played match is described as it was just before it. */
  asOf: string | null }

const NAME: Record<Side, string> = { red: 'Red', blue: 'Blue' }

function level(standing: number): string {
  return standing >= 75 ? 'strong' : standing >= 40 ? 'middle' : 'weak'
}

function SkillCell({ skill }: { skill: TeamSkill }) {
  if (skill.standing === null) return <td className="skill-cell num"><span className="muted" title={MISSING[skill.missing ?? 'no_value']}>—</span></td>
  const n = Math.round(skill.standing)
  return <td className="skill-cell num" data-level={level(skill.standing)}><span>{n}</span></td>
}

/** All six robots against the six skills: 0 to 100 is the share of the other teams at this event the robot beats. */
export function RobotSkills({ data, red, blue, side, eventKey }: { data: EventSkills; red: number[]; blue: number[]; side: Side; eventKey: string }) {
  const ours = useOurTeam()
  const mine = ours !== null && (side === 'red' ? red : blue).includes(ours)
  const skills = new Map(data.teams.map((t) => [t.team_number, t.skills]))
  const rows = side === 'red' ? [['red', red], ['blue', blue]] as const : [['blue', blue], ['red', red]] as const
  // A skill nobody in this match has a number for would be a column of dashes.
  const shown = SKILLS.filter(({ skill }) => [...red, ...blue].some((t) => skills.get(t)?.[skill].standing != null))
  const none = SKILLS.filter((s) => !shown.includes(s))
  if (shown.length === 0) return <p className="muted">No numbers for these robots yet. They appear once matches are played or scouted.</p>
  return (
    <>
      <div className="table-scroll">
        <table className="grid compact skills-table">
          <caption className="visually-hidden">What each robot is good at, from 0 to 100</caption>
          <thead><tr><th scope="col">Robot</th>{shown.map((s) => <th scope="col" className="num" key={s.skill}>{s.label}</th>)}</tr></thead>
          <tbody>
            {rows.map(([color, teams], i) => (
              <Fragment key={color}>
                <tr className="day-row"><th scope="colgroup" colSpan={shown.length + 1} className={`score-${color}`}>
                  {color === 'red' ? 'Red' : 'Blue'} alliance{mine ? (i === 0 ? ' (us)' : ' (opponents)') : ''}</th></tr>
                {teams.map((team) => (
                  <tr key={team} className={ourRowClass(team, ours)}>
                    <th scope="row"><PageLink to={teamPath(eventKey, team)}>{team}</PageLink><OursMark team={team} ours={ours} /></th>
                    {shown.map((s) => { const skill = skills.get(team)?.[s.skill]
                      return skill ? <SkillCell key={s.skill} skill={skill} /> : <td key={s.skill} className="num muted">—</td> })}
                  </tr>
                ))}
              </Fragment>
            ))}
          </tbody>
        </table>
      </div>
      <p className="small muted">90 means better than 90% of the other teams here.
        {none.length > 0 && ` No numbers yet for ${none.map((s) => s.label.toLowerCase()).join(', ')}.`}</p>
    </>
  )
}

function KeyRobot({ title, best, eventKey, tone }: { title: string; best: ReturnType<typeof bestScorer>;
  eventKey: string; tone: Side }) {
  return (
    <div className={`key-robot alliance-border-${tone}`}>
      <span className="key-label">{title}</span>
      {best ? <><strong className="key-value"><PageLink to={teamPath(eventKey, best.team)}>{best.team}</PageLink></strong>
        <span className="small muted">{best.standing === 100 ? 'the best scorer at this event' : `scores better than ${Math.round(best.standing)}% of teams here`}</span></>
        : <span className="muted">Not known until every robot on that side has a scoring number.</span>}
    </div>
  )
}

/** Who to stop, who scores for us, and the skills of all six robots. */
export function MatchKeys({ match, news = 0 }: { match: BriefMatch; news?: number }) {
  const allowed = useAuth().can('team_analytics')
  const ourTeam = useOurTeam()
  const { data, error, loading, reload } = useLoad(async () => (allowed ? teamSkills(match.eventKey, match.asOf) : null),
    [match.eventKey, match.asOf, news, allowed])
  if (!allowed) return null
  const skills = new Map((data?.teams ?? []).map((t) => [t.team_number, t.skills]))
  const [ours, theirs] = match.side === 'red' ? [match.red, match.blue] : [match.blue, match.red]
  const other: Side = match.side === 'red' ? 'blue' : 'red'
  const mine = ourTeam !== null && ours.includes(ourTeam)
  return (
    <section className="card" aria-labelledby="keys-heading">
      <h2 id="keys-heading">Robots to know</h2>
      {error != null && <PartUnavailable what="the robots' skills" error={error} retry={reload} />}
      {loading && !data && <p className="loading" role="status">Loading the robots&apos; skills…</p>}
      {data && (
        <>
          <div className="key-robots">
            <KeyRobot title={mine ? 'Stop this one' : `${NAME[other]}'s best scorer`} best={bestScorer(theirs, skills)} eventKey={match.eventKey} tone={other} />
            <KeyRobot title={mine ? 'Our best scorer' : `${NAME[match.side]}'s best scorer`} best={bestScorer(ours, skills)} eventKey={match.eventKey} tone={match.side} />
          </div>
          <RobotSkills data={data} red={match.red} blue={match.blue} side={match.side} eventKey={match.eventKey} />
        </>
      )}
    </section>
  )
}

const PART: Record<string, string> = { auto: 'auto', teleop: 'teleop', endgame: 'endgame' }

/** The newest plan a coach of ours saved for this alliance. */
export function SavedPlan({ matchKey, side, news = 0, level = 2, canMake = false }: { matchKey: string; side: Side; news?: number;
  level?: 2 | 3; /** The page lets a coach make a plan, so say so when there is none; elsewhere no plan shows nothing. */ canMake?: boolean }) {
  const { can } = useAuth()
  const allowed = can('strategy_tools') || can('match_plan_view')
  const ours = useOurTeam()
  const { data, error, reload } = useLoad(async () => (allowed ? savedPlans(matchKey) : null), [matchKey, news, allowed])
  if (!allowed || (!data && error == null)) return null
  const Heading = `h${level}` as const
  const plan = data?.plans.find((p) => p.side === side)
  if (error == null && !plan && !canMake) return null
  return (
    <section className={level === 2 ? 'card' : 'saved-plan'} aria-labelledby={`plan-${side}`}>
      <Heading id={`plan-${side}`}>Our plan</Heading>
      {error != null && <PartUnavailable what="our saved plan" error={error} retry={reload} />}
      {data && !plan && <p className="muted">No plan saved for this alliance yet. Make one under “Make or compare plans”.</p>}
      {plan && (
        <>
          <ol className="robot-plan">
            {plan.strategy.robots.map((r) => (
              <li key={r.team_number}><strong>{r.team_number}<OursMark team={r.team_number} ours={ours} /></strong>
                <span>{roleText(r)}{(r.components ?? COMPONENTS).length > 0
                  ? <span className="muted small"> · scores in {(r.components ?? COMPONENTS).map((c) => PART[c] ?? c).join(', ')}</span>
                  : <span className="muted small"> · no scoring</span>}</span></li>
            ))}
          </ol>
          <p className="small muted">Saved by {plan.author}{plan.saved_at && <>, <When value={plan.saved_at} /></>}</p>
        </>
      )}
    </section>
  )
}

/** The whole brief under a match's win chance. The plan comes first when it is ours to carry out. */
export function MatchBrief({ match, news = 0, saved = 0 }: { match: BriefMatch; news?: number; /** Counts plans saved on this page. */ saved?: number }) {
  const { can } = useAuth()
  return (
    <>
      <MatchKeys match={match} news={news} />
      <SavedPlan matchKey={match.matchKey} side={match.side} news={news + saved} canMake={can('strategy_tools') && match.asOf === null} />
      <RoleIdeas matchKey={match.matchKey} side={match.side} news={news} played={match.asOf !== null} />
      <MatchNotebook eventKey={match.eventKey} red={match.red} blue={match.blue} />
    </>
  )
}
