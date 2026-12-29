// The match board (2026-12-29): our next match in text a drive team can read from across the pit or on a phone in the
// queue. Times are the schedule's; events run late, so the board never says a match has started.

import { useEffect, useRef, useState } from 'react'
import { Link, useSearchParams } from 'react-router-dom'

import { dashboardApi, type Side } from '../api/dashboard'
import type { ScheduledMatchOut } from '../api/generated'
import { useAuth } from '../auth/authState'
import { useLoad } from '../components/common'
import { DataFreshness } from '../components/DataFreshness'
import { PageHeader } from '../dashboard/common'
import { CalibratedProbabilityView, OddsView } from '../dashboard/display'
import { strategyUnavailable } from '../dashboard/labels'
import { matchLabel, matchPath } from '../dashboard/routing'
import { roleText } from '../dashboard/strategyModel'
import { useOurTeam } from '../team/ours'
import { untilText, useEventKey, useMatches } from './eventData'
import { PartUnavailable } from './EventParts'
import { useEventName } from './events'
import { teamScouting } from '../auth/api'

const UPCOMING = 4

function sideOf(match: ScheduledMatchOut, team: number): Side | null {
  return match.red_team_numbers.includes(team) ? 'red' : match.blue_team_numbers.includes(team) ? 'blue' : null
}

const clock = (value: string) => new Date(value).toLocaleTimeString([], { hour: 'numeric', minute: '2-digit' })

function useNow(): number {
  const [now, setNow] = useState(() => Date.now())
  useEffect(() => {
    const timer = window.setInterval(() => setNow(Date.now()), 10_000)
    return () => window.clearInterval(timer)
  }, [])
  return now
}

/** Keeps the screen on while the board is open, where the browser can. */
function useScreenOn() {
  useEffect(() => {
    let lock: WakeLockSentinel | null = null
    let open = true
    const ask = () => {
      if (document.visibilityState !== 'visible' || !('wakeLock' in navigator)) return
      navigator.wakeLock.request('screen').then((got) => { if (open) lock = got; else void got.release() }, () => undefined)
    }
    ask()
    document.addEventListener('visibilitychange', ask) // the browser drops it whenever the page is hidden
    return () => { open = false; document.removeEventListener('visibilitychange', ask); void lock?.release() }
  }, [])
}

export function MatchBoardPage() {
  const [params] = useSearchParams()
  const [eventKey, , loading] = useEventKey(params.get('event'))
  const eventName = useEventName(eventKey)
  const ours = useOurTeam()
  const matches = useMatches(eventKey)
  const [news, setNews] = useState(0)
  const board = useRef<HTMLDivElement>(null)
  useScreenOn()
  const mine = (matches.data ?? []).filter((m) => ours !== null && sideOf(m, ours) !== null)
  const left = mine.filter((m) => !m.result)
  const next = left[0]
  const last = mine.filter((m) => m.result).pop()
  return (
    <>
      <PageHeader title="Match board" crumbs={[{ to: '/drive-team', label: 'Drive team' }]} subtitle={eventKey ? eventName : undefined}
        actions={document.fullscreenEnabled ? <button type="button" className="secondary"
          onClick={() => void board.current?.requestFullscreen().catch(() => undefined)}>Full screen</button> : undefined} />
      <div ref={board} className="match-board">
        {eventKey && <DataFreshness eventKey={eventKey} onChanged={() => { setNews((n) => n + 1); void matches.reload() }} />}
        {matches.error != null && <PartUnavailable what="your matches" error={matches.error} retry={matches.reload} />}
        {!eventKey ? (loading ? <p className="loading" role="status">Loading…</p>
          : <p className="muted">No event chosen yet. An administrator can list the team&apos;s events in Team &gt; Settings.</p>)
          : matches.loading && !matches.data?.length ? <p className="loading" role="status">Loading your matches…</p>
            : next && ours !== null ? <NextMatch key={next.match_key} match={next} ours={ours} eventKey={eventKey} news={news} />
              : matches.data && <p className="board-title">{mine.length ? 'Every match on the schedule is played.' : 'No matches on the schedule yet.'}</p>}
        {last?.result && ours !== null && <LastMatch match={last} side={sideOf(last, ours)!} />}
        {left.length > 1 && ours !== null && (
          <section aria-labelledby="board-later">
            <h2 id="board-later">After that</h2>
            <ul className="board-later">
              {left.slice(1, 1 + UPCOMING).map((m) => {
                const side = sideOf(m, ours)!
                return (
                  <li key={m.match_key}><Link to={matchPath(m.match_key)}>{matchLabel(m)}</Link>
                    <span className={`alliance-${side}`}>{side === 'red' ? 'Red' : 'Blue'}</span>
                    <span>{m.scheduled_time ? clock(m.scheduled_time) : 'time not set'}</span></li>
                )
              })}
            </ul>
          </section>
        )}
      </div>
    </>
  )
}

function LastMatch({ match, side }: { match: ScheduledMatchOut; side: Side }) {
  const { score_red: red, score_blue: blue } = match.result!
  if (red === null || blue === null) return null
  const [us, them] = side === 'red' ? [red, blue] : [blue, red]
  return <p className="board-last">Last match, {matchLabel(match)}: <strong>{us > them ? 'won' : us < them ? 'lost' : 'tied'} {us}–{them}</strong></p>
}

function NextMatch({ match, ours, eventKey, news }: { match: ScheduledMatchOut; ours: number; eventKey: string; news: number }) {
  const now = useNow()
  const { can } = useAuth()
  const side = sideOf(match, ours)!
  const [us, them] = side === 'red' ? [match.red_team_numbers, match.blue_team_numbers] : [match.blue_team_numbers, match.red_team_numbers]
  const chance = useLoad(() => dashboardApi.matchWinProbability(match.match_key), [match.match_key, news])
  const plan = useLoad(async () => (can('strategy_tools') || can('match_plan_view')
    ? dashboardApi.matchRecommend(match.match_key, { side }) : null), [match.match_key, side, news])
  // What our scouts said about defense, the one thing worth knowing about an opponent at a glance. The page works without it.
  const notes = useLoad(async () => (can('scouting_view') ? (await teamScouting.teams(eventKey, them)).teams : []), [eventKey, them.join(',')])
  const defends = (team: number) => {
    const profile = notes.data?.find((t) => t.team_number === team)?.profile
    return profile && !profile.defense_insufficient_data ? profile.defense_score : null
  }
  const role = (team: number) => plan.data?.recommended?.strategy.robots.find((r) => r.team_number === team)
  return (
    <section className={`board-next board-${side}`} aria-labelledby="board-next">
      <h2 id="board-next" className="board-title"><Link to={matchPath(match.match_key)}>{matchLabel(match)}</Link>
        <span className={`alliance-${side}`}>{side === 'red' ? 'Red alliance' : 'Blue alliance'}</span></h2>
      {match.scheduled_time ? <p className="board-time"><strong>{untilText(Date.parse(match.scheduled_time) - now)}</strong>{' '}
        <span>scheduled {clock(match.scheduled_time)}</span></p> : <p className="board-time">time not set</p>}
      <div className="board-teams">
        <div><h3>With us</h3>
          <ul>{us.map((t) => <li key={t}><strong>{t}</strong>{t === ours && <span className="ours-tag">Us</span>}
            {role(t) && <span>{roleText(role(t)!)}</span>}</li>)}</ul></div>
        <div><h3>Against us</h3>
          <ul>{them.map((t) => <li key={t}><strong>{t}</strong>
            {defends(t) !== null && <span>defense {defends(t)!.toFixed(1)} of 5</span>}</li>)}</ul></div>
      </div>
      {chance.error != null ? <PartUnavailable what="the chance to win" error={chance.error} retry={chance.reload} />
        : chance.data && <CalibratedProbabilityView value={chance.data.win_probability} />}
      {plan.error != null && <PartUnavailable what="the plan" error={plan.error} retry={plan.reload} />}
      {plan.data?.recommended && <p className="small">Jobs come from the AI recommendation. Odds of winning: <OddsView odds={plan.data.recommended.odds} /></p>}
      {plan.data && !plan.data.recommended && plan.data.unavailable_reasons.length > 0
        && <p className="small muted">No plan for this match: {strategyUnavailable(plan.data.unavailable_reasons).join(' ')}</p>}
    </section>
  )
}
