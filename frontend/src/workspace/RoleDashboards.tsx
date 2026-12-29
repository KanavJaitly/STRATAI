// The drive team / strategy dashboard, plus /home, which sends a signed-in member to their role's home. It lives in the
// same shell and navigation as every other StratAI page and links into the existing event, match and team pages; what it
// shows follows the member's permissions (and the API enforces them).

import { useState, type FormEvent } from 'react'
import { Link, Navigate } from 'react-router-dom'

import { dashboardApi } from '../api/dashboard'
import { ErrorNotice, LoadState, SuccessNotice, useAction, useLoad, When } from '../components/common'
import { DataFreshness } from '../components/DataFreshness'
import { AllianceTeams, PageHeader } from '../dashboard/common'
import { CalibratedProbabilityView, OddsView } from '../dashboard/display'
import { strategyUnavailable } from '../dashboard/labels'
import { roleText } from '../dashboard/strategyModel'
import { OursMark } from '../team/OursMark'
import { useOurTeam } from '../team/ours'
import { matchLabel as dashboardMatchLabel, matchPath, teamPath } from '../dashboard/routing'
import { teamScouting } from '../auth/api'
import { useAuth } from '../auth/authState'
import { homeFor } from '../auth/roles'
import { matchLabel, teamsOf, useEventKey, useMatches } from './eventData'
import { PredictionScorecardCard } from './PredictionScorecard'
import { RoleIdeas } from './RoleIdeas'
import { ScoutingCoverageCard } from './ScoutingCoverage'
import { EventSection, PartUnavailable } from './EventParts'
import { useEventName } from './events'
import { AnswerSummaries } from './Questions'
import { Rating } from './Rating'

export function HomeRedirect() {
  const { ready, signedIn, role } = useAuth()
  if (!ready) return <p className="muted" role="status">Checking your sign-in…</p>
  return <Navigate to={signedIn ? homeFor(role) : '/auth/login'} replace />
}

// --- drive team / strategy ---------------------------------------------------------------------------------------

export function DriveTeamDashboardPage() {
  const { can } = useAuth()
  const [eventKey, setEventKey, , teamEvents] = useEventKey()
  const eventName = useEventName(eventKey)
  const event = encodeURIComponent(eventKey)
  const tools = [
    { permission: 'event_analysis', title: 'Rankings', text: 'Predicted rankings and the strongest teams.',
      to: `/events/${event}` },
    { permission: 'match_predictions', title: 'Match predictions', text: 'Each alliance’s chance to win every match.',
      to: `/events/${event}?tab=matches` },
    { permission: 'team_analytics', title: 'Team comparisons', text: 'Compare the teams at this event.',
      to: `/events/${event}?tab=teams` },
    { permission: 'qualification_forecast', title: 'Forecast', text: 'How many matches each team should win.',
      to: `/events/${event}?tab=forecast` },
    { permission: 'alliance_selection', title: 'Live alliance selection',
      text: 'Record each pick as it happens; your picks update after every one.',
      to: `/alliance-selection/live?event=${event}` },
    { permission: 'strategy_tools', title: 'Strategy lab', text: 'Assess and compare match strategies.',
      to: `/events/${event}/strategy-lab` },
  ].filter((tool) => can(tool.permission))

  return (
    <div>
      <PageHeader title="Drive team"
        actions={eventKey ? <Link className="button-link" to={`/drive-team/board?event=${event}`}>Match board</Link> : undefined} />
      {/* Read between matches in a few seconds: our next match, its field bar and what each robot does, first. */}
      {eventKey && <NextMatchCard key={eventKey} eventKey={eventKey} />}
      <EventSection eventKey={eventKey} onChange={setEventKey} events={teamEvents} />
      {!eventKey ? <p className="notice notice-info">Choose an event to open its tools.</p> : (
        <>
          <section className="card">
            <h2>Tools for {eventName}</h2>
            <div className="tool-grid">
              {tools.map((tool) => (
                <Link key={tool.title} className="tool-card" to={tool.to}>
                  <strong>{tool.title}</strong><span className="muted small">{tool.text}</span>
                </Link>
              ))}
              {tools.length === 0 && <p className="muted">Your role has no strategy tools enabled.</p>}
            </div>
          </section>
          {can('scouting_view') && <ScoutingCoverageCard eventKey={eventKey} />}
          {can('scouting_assign') && <AssignmentsCard eventKey={eventKey} />}
          <PredictionScorecardCard eventKey={eventKey} asOf={null} />
          {can('scouting_view') && <ScoutingSummaryCard eventKey={eventKey} />}
        </>
      )}
    </div>
  )
}

/** Our team's next match at the event (the last one, once every match is played), its win probability as a field
 * bar, and what each of our robots does in the strategy engine's recommendation, with the engine's own label. */
function NextMatchCard({ eventKey }: { eventKey: string }) {
  const ours = useOurTeam()
  const matches = useMatches(eventKey)
  const ourMatches = (matches.data ?? []).filter((m) => ours !== null
    && (m.red_team_numbers.includes(ours) || m.blue_team_numbers.includes(ours)))
  const upcoming = ourMatches.find((m) => !m.result)
  const match = upcoming ?? ourMatches[ourMatches.length - 1] ?? null
  const side = match && ours !== null && match.red_team_numbers.includes(ours) ? 'red' : 'blue'
  const [news, setNews] = useState(0) // counts the times new results arrived
  const freshness = <DataFreshness eventKey={eventKey} onChanged={() => { setNews((n) => n + 1); void matches.reload() }} />
  if (matches.loading && !matches.data) return <LoadState loading error={null} />
  if (!match) {
    return (
      <section className="card next-match">
        {freshness}
        {matches.error ? <PartUnavailable what="your matches" error={matches.error} retry={matches.reload} />
          : <p className="muted">{ours === null ? 'Your team is not known, so its matches cannot be shown.'
            : `Team ${ours} has no matches listed at this event yet.`}</p>}
      </section>
    )
  }
  return (
    <section className="card next-match instant" aria-labelledby="next-match-heading">
      {freshness}
      {matches.error != null && <PartUnavailable what="the latest match list" error={matches.error} retry={matches.reload} />}
      <p className="next-match-kicker">{upcoming ? 'Next match' : 'Last match (every match is played)'}</p>
      <h2 id="next-match-heading" className="next-match-title">
        <Link to={matchPath(match.match_key)}>{dashboardMatchLabel(match)}</Link>
        <span className={`next-match-side alliance-${side}`}>{side === 'red' ? 'Red' : 'Blue'} alliance</span>
      </h2>
      <p className="muted"><When value={match.scheduled_time} />
        {match.result && <> · result <span className="score-red">{match.result.score_red}</span> – <span className="score-blue">{match.result.score_blue}</span></>}</p>
      <p className="alliances-line"><AllianceTeams teams={match.red_team_numbers} eventKey={eventKey} tone="red" />{' '}
        <span className="muted">vs</span>{' '}<AllianceTeams teams={match.blue_team_numbers} eventKey={eventKey} tone="blue" /></p>
      {/* Keyed by the match: when the next match changes, the last one's numbers never stand under the new one. */}
      <NextMatchNumbers key={`${match.match_key}:${side}`} matchKey={match.match_key} side={side} news={news} />
    </section>
  )
}

/** One match's chance to win and plan. New results (`news`) read both again; what is on screen stays meanwhile. */
function NextMatchNumbers({ matchKey, side, news }: { matchKey: string; side: 'red' | 'blue'; news: number }) {
  const { can } = useAuth()
  const ours = useOurTeam()
  const winProbability = useLoad(async () => (can('match_predictions')
    ? dashboardApi.matchWinProbability(matchKey) : null), [matchKey, news])
  const plan = useLoad(async () => (can('strategy_tools') || can('match_plan_view')
    ? dashboardApi.matchRecommend(matchKey, { side }) : null), [matchKey, side, news])
  const robots = plan.data?.recommended?.strategy.robots ?? []
  return (
    <>
      {winProbability.error != null
        ? <PartUnavailable what="the chance to win" error={winProbability.error} retry={winProbability.reload} />
        : winProbability.data ? <CalibratedProbabilityView value={winProbability.data.win_probability} />
          : winProbability.loading && <p className="loading" role="status">Loading the chance to win…</p>}
      {plan.error != null ? <PartUnavailable what="the plan" error={plan.error} retry={plan.reload} />
        : plan.loading && !plan.data && <p className="loading" role="status">Working out the plan…</p>}
      {plan.error == null && robots.length > 0 && plan.data?.recommended && (
        <div className="next-match-plan">
          <h3>What each robot does</h3>
          <ol className="robot-plan">
            {robots.map((r) => (
              <li key={r.team_number}><strong>{r.team_number}</strong><OursMark team={r.team_number} ours={ours} />
                <span>{roleText(r)}</span></li>
            ))}
          </ol>
          <p className="small">AI recommendation. Odds of winning: <OddsView odds={plan.data.recommended.odds} /></p>
        </div>
      )}
      {plan.error == null && plan.data && !plan.data.recommended && plan.data.unavailable_reasons.length > 0 && (
        <p className="small muted">No plan for this match: {strategyUnavailable(plan.data.unavailable_reasons).join(' ')}</p>
      )}
      <RoleIdeas matchKey={matchKey} side={side} news={news} />
    </>
  )
}

export function ScoutingSummaryCard({ eventKey }: { eventKey: string }) {
  const summary = useLoad(() => teamScouting.summary(eventKey), [eventKey])
  const eventName = useEventName(eventKey)
  return (
    <section className="card">
      <h2>Your team&apos;s scouting at {eventName}</h2>
      <p className="muted small">Only your own scouts&apos; reports, private to your team. Defense and feeding come only from
        what scouts recorded, from 0 to 5. A number appears once a team has at least two ratings.</p>
      <LoadState loading={summary.loading} error={summary.error} />
      {summary.data && (summary.data.teams.length === 0 ? <p className="muted">No reports yet for this event.</p> : (
        <div className="table-scroll">
          <table>
            <thead><tr><th scope="col">Team</th><th scope="col">Reports</th><th scope="col">Defense</th>
              <th scope="col">Feeding</th><th scope="col">Your questions</th></tr></thead>
            <tbody>
              {summary.data.teams.map((t) => (
                <tr key={t.team_number}>
                  <th scope="row"><Link to={teamPath(eventKey, t.team_number)}>{t.team_number}</Link></th>
                  <td>{t.reports} <span className="muted small">({t.scouts} scout{t.scouts === 1 ? '' : 's'})</span></td>
                  <td><Rating of={t.profile} what="defense" /></td>
                  <td><Rating of={t.profile} what="feeding" /></td>
                  <td><AnswerSummaries answers={t.answers} /></td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      ))}
    </section>
  )
}

function AssignmentsCard({ eventKey }: { eventKey: string }) {
  const { session } = useAuth()
  const matches = useMatches(eventKey)
  const scouts = useLoad(() => teamScouting.scouts(), [])
  const assignments = useLoad(() => teamScouting.assignments({ mine: false, event_key: eventKey }), [eventKey])
  const action = useAction()
  const [form, setForm] = useState({ match: '', team: '', scout: '' })
  const match = matches.data?.find((m) => m.match_key === form.match)
  const verified = session.workspace?.verification_status === 'verified'

  async function submit(event: FormEvent) {
    event.preventDefault()
    const ok = await action.run(() => teamScouting.createAssignment({ match_key: form.match,
      team_number: Number(form.team), membership_id: Number(form.scout) }), 'Assignment created.')
    if (ok) { setForm({ ...form, team: '' }); await assignments.reload() }
  }

  return (
    <section className="card">
      <h2>Scouting assignments</h2>
      {verified ? (
        <form onSubmit={submit} className="form-row" aria-label="Assign a scout">
          <label>Match
            <select value={form.match} required onChange={(e) => setForm({ ...form, match: e.target.value, team: '' })}>
              <option value="">Choose…</option>
              {(matches.data ?? []).map((m) => <option key={m.match_key} value={m.match_key}>{matchLabel(m)}</option>)}
            </select>
          </label>
          <label>Team
            <select value={form.team} required onChange={(e) => setForm({ ...form, team: e.target.value })}>
              <option value="">Choose…</option>
              {teamsOf(match).map(({ team, color }) => <option key={team} value={team}>{team} ({color})</option>)}
            </select>
          </label>
          <label>Scout
            <select value={form.scout} required onChange={(e) => setForm({ ...form, scout: e.target.value })}>
              <option value="">Choose…</option>
              {(scouts.data ?? []).map((s) => <option key={s.membership_id} value={s.membership_id}>{s.name}</option>)}
            </select>
          </label>
          <button type="submit" disabled={action.busy}>Assign</button>
        </form>
      ) : <p className="muted">Assignments open once your workspace is verified.</p>}
      <ErrorNotice error={action.error} />
      <SuccessNotice message={action.message} />
      <LoadState loading={assignments.loading} error={assignments.error || matches.error} />
      {assignments.data && assignments.data.length > 0 && (
        <table>
          <thead><tr><th scope="col">Match</th><th scope="col">Team</th><th scope="col">Scout</th><th scope="col" /></tr></thead>
          <tbody>
            {assignments.data.map((a) => (
              <tr key={a.assignment_id}>
                <td>{matchLabel(a)}</td><td>{a.team_number}</td><td>{a.assigned_to}</td>
                <td><button type="button" className="link" disabled={action.busy} onClick={async () => {
                  if (await action.run(() => teamScouting.cancelAssignment(a.assignment_id), 'Assignment cancelled.')) {
                    await assignments.reload()
                  }
                }}>Cancel</button></td>
              </tr>
            ))}
          </tbody>
        </table>
      )}
    </section>
  )
}
