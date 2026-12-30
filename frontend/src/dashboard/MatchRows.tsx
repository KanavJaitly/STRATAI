// Matches as face-offs (Sven, 2026-12-30): the red robots on the left, the blue ones on the right, and between them the score over
// a bar that leans from the middle toward the winner, longer the bigger the win. It is the same field the win-chance bar draws.
// One table for the event page and the team page, so they never disagree.

import { Fragment, type ReactNode } from 'react'

import type { ScheduledMatchOut } from '../api/generated'
import { PageLink } from '../auth/guards'
import { AllianceRobots } from './common'
import { reasonText } from './labels'
import { matchLabel, matchPath } from './routing'
import { outcome, type Outcome } from './teamResults'

const WORDS: Record<Outcome, string> = { W: 'Won', L: 'Lost', T: 'Tied', DQ: 'Disqualified', '–': 'No winner' }
const timeOf = (iso: string) => new Date(iso).toLocaleTimeString(undefined, { hour: 'numeric', minute: '2-digit' })
const dayOf = (m: ScheduledMatchOut) => (m.scheduled_time
  ? new Date(m.scheduled_time).toLocaleDateString(undefined, { weekday: 'long', month: 'short', day: 'numeric' }) : 'No scheduled time')

export function MatchRows({ matches, eventKey, focus, caption, extras = [] }: { matches: ScheduledMatchOut[]; eventKey: string;
  /** The team whose result is written beside each match it plays in. */ focus: number | null; caption: string;
  extras?: { head: ReactNode; cell: (m: ScheduledMatchOut) => ReactNode }[] }) {
  // Every bar shares one scale: the biggest win in this list reaches the edge.
  const widest = Math.max(1, ...matches.map((m) => (m.result ? Math.abs(m.result.score_red - m.result.score_blue) : 0)))
  return (
    <div className="table-scroll faceoff-scroll">
      <table className="faceoff">
        <caption className="visually-hidden">{caption}</caption>
        <thead><tr><th scope="col">Match</th><th scope="col" className="face-red">Red</th><th scope="col" className="face-score">Score</th>
          <th scope="col">Blue</th>{extras.map((x, i) => <th scope="col" key={i}>{x.head}</th>)}</tr></thead>
        <tbody>
          {matches.map((m, i) => {
            const plays = focus !== null && (m.red_team_numbers.includes(focus) || m.blue_team_numbers.includes(focus))
            const how = plays && m.result ? outcome(m, focus) : null
            const out = m.disqualified_team_numbers ?? []
            return (
              <Fragment key={m.match_key}>
                {(i === 0 || dayOf(m) !== dayOf(matches[i - 1])) && <tr className="face-day"><th scope="colgroup" colSpan={4 + extras.length}>{dayOf(m)}</th></tr>}
                <tr>
                  <th scope="row"><PageLink to={matchPath(m.match_key)}>{matchLabel(m)}</PageLink>
                    <span className="face-when">{m.scheduled_time && <time dateTime={m.scheduled_time}>{timeOf(m.scheduled_time)}</time>}
                      {how && <strong className={how === 'W' ? 'face-won' : undefined}> · {WORDS[how]}</strong>}
                      {plays && focus !== null && m.surrogate_team_numbers?.includes(focus) && ' · surrogate'}</span></th>
                  <td className="face-red"><AllianceRobots teams={m.red_team_numbers} eventKey={eventKey} tone="red" out={out} /></td>
                  <td className="face-score">{m.result ? <Lean result={m.result} widest={widest} />
                    : <span className="muted small">{reasonText(m.result_withheld_reason ?? 'not_played')}</span>}</td>
                  <td className="face-blue"><AllianceRobots teams={m.blue_team_numbers} eventKey={eventKey} tone="blue" out={out} /></td>
                  {extras.map((x, n) => <td key={n} className="face-extra">{x.cell(m)}</td>)}
                </tr>
              </Fragment>
            )
          })}
        </tbody>
      </table>
    </div>
  )
}

function Lean({ result, widest }: { result: NonNullable<ScheduledMatchOut['result']>; widest: number }) {
  const { score_red: red, score_blue: blue, winning_alliance: winner } = result
  const side = red > blue ? 'red' : 'blue'
  return (
    <span className="lean">
      <span className="lean-points"><span className={winner === 'red' ? 'score-red' : 'lean-lost'}>{red}</span>
        <span className="visually-hidden"> to </span>
        <span className={winner === 'blue' ? 'score-blue' : 'lean-lost'}>{blue}</span></span>
      <span className="visually-hidden">{winner === 'tie' ? ', tied' : winner ? `, ${winner} won` : ', no recorded winner'}</span>
      <span className="lean-track" aria-hidden="true">
        {red !== blue && <span className={`lean-${side}`} style={{ width: `${(Math.abs(red - blue) / widest) * 50}%` }} />}</span>
    </span>
  )
}
