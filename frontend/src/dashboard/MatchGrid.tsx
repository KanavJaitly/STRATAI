// Matches drawn as a field (Sven, 2026-12-30): red robots on the left, blue on the right, the winning side in bold with its score
// filled in, and the team the page is about boxed. One table for the event page and the team page, so they never disagree.

import { Fragment, type ReactNode } from 'react'

import type { ScheduledMatchOut } from '../api/generated'
import { PageLink } from '../auth/guards'
import { useOurTeam } from '../team/ours'
import { reasonText } from './labels'
import { matchLabel, matchPath, teamPath } from './routing'
import { outcome, type Outcome } from './teamResults'

const WORDS: Record<Outcome, string> = { W: 'won', L: 'lost', T: 'tied', DQ: 'disqualified', '–': 'no recorded winner' }
const timeOf = (iso: string) => new Date(iso).toLocaleTimeString(undefined, { hour: 'numeric', minute: '2-digit' })
const dayOf = (m: ScheduledMatchOut) => (m.scheduled_time
  ? new Date(m.scheduled_time).toLocaleDateString(undefined, { weekday: 'long', month: 'short', day: 'numeric' }) : 'No scheduled time')

export function MatchGrid({ matches, eventKey, focus, caption, extras = [] }: { matches: ScheduledMatchOut[]; eventKey: string;
  /** The team to box, with its result beside each match it plays in. */ focus: number | null; caption: string;
  extras?: { head: ReactNode; cell: (m: ScheduledMatchOut) => ReactNode }[] }) {
  const ours = useOurTeam()
  const columns = 9 + extras.length
  return (
    <div className="table-scroll match-grid-scroll">
      <table className="match-grid">
        <caption className="visually-hidden">{caption}</caption>
        <thead><tr><th scope="col">Match</th><th scope="colgroup" colSpan={3} className="head-red">Red alliance</th>
          <th scope="colgroup" colSpan={3} className="head-blue">Blue alliance</th><th scope="colgroup" colSpan={2}>Score</th>
          {extras.map((x, i) => <th scope="col" key={i}>{x.head}</th>)}</tr></thead>
        <tbody>
          {matches.map((m, i) => {
            const plays = focus !== null && (m.red_team_numbers.includes(focus) || m.blue_team_numbers.includes(focus))
            const how = plays && m.result ? outcome(m, focus) : null
            const winner = m.result?.winning_alliance
            return (
              <Fragment key={m.match_key}>
                {(i === 0 || dayOf(m) !== dayOf(matches[i - 1])) && <tr className="grid-day"><th scope="colgroup" colSpan={columns}>{dayOf(m)}</th></tr>}
                <tr>
                  <th scope="row"><span className="grid-name"><PageLink to={matchPath(m.match_key)}>{matchLabel(m)}</PageLink>
                    {m.scheduled_time && <time className="muted" dateTime={m.scheduled_time}>{timeOf(m.scheduled_time)}</time>}
                    {plays && focus !== null && m.surrogate_team_numbers?.includes(focus) && <span className="muted">surrogate</span>}
                    {how && <strong className={`how how-${how === 'W' ? 'won' : 'other'}`}><span aria-hidden="true">{how}</span>
                      <span className="visually-hidden">{WORDS[how]}</span></strong>}</span></th>
                  <Robots teams={m.red_team_numbers} side="red" match={m} won={winner === 'red'} {...{ eventKey, focus, ours }} />
                  <Robots teams={m.blue_team_numbers} side="blue" match={m} won={winner === 'blue'} {...{ eventKey, focus, ours }} />
                  {m.result ? <><Score side="red" points={m.result.score_red} won={winner === 'red'} />
                    <Score side="blue" points={m.result.score_blue} won={winner === 'blue'} /></>
                    : <td colSpan={2} className="grid-none">{reasonText(m.result_withheld_reason ?? 'not_played')}</td>}
                  {extras.map((x, n) => <td key={n} className="grid-extra">{x.cell(m)}</td>)}
                </tr>
              </Fragment>
            )
          })}
        </tbody>
      </table>
    </div>
  )
}

function Score({ side, points, won }: { side: 'red' | 'blue'; points: number; won: boolean }) {
  return <td className={`grid-score grid-${side}${won ? ' won' : ''}`}>{points}{won && <>{' '}<span className="visually-hidden">(won)</span></>}</td>
}

function Robots({ teams, side, match, won, eventKey, focus, ours }: { eventKey: string; focus: number | null; ours: number | null; teams: number[]; side: 'red' | 'blue'; match: ScheduledMatchOut; won: boolean }) {
  // Three cells a side. A side with a fourth (backup) robot shows it in the third; a missing one is an empty cell.
  return [0, 1, 2].map((n) => (
    <td key={n} className={`grid-robot grid-${side}${won ? ' won' : ''}`}>
      {(n === 2 ? teams.slice(2) : teams.slice(n, n + 1)).map((t) => {
        const out = match.disqualified_team_numbers?.includes(t)
        return <Fragment key={t}>{' '}<PageLink to={teamPath(eventKey, t)}
          className={`${t === focus ? 'boxed' : ''}${t === ours ? ' ours' : ''}${out ? ' out' : ''}`}>{t}
          {out && <span className="visually-hidden"> (disqualified)</span>}{t === ours && <span className="visually-hidden"> (our team)</span>}</PageLink></Fragment>
      })}
    </td>
  ))
}
