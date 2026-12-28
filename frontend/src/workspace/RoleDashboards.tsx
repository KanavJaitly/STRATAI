// The drive team / strategy dashboard and the scouting dashboard (administrators only since the single-team change),
// plus /home, which sends a signed-in member to their role's home. Both live in the same shell and navigation as every other StratAI page and link into the existing
// event, match and team pages; what each shows follows the member's permissions (and the API enforces them).

import { useEffect, useMemo, useState, type FormEvent } from 'react'
import { Link, Navigate } from 'react-router-dom'

import { ApiRequestError } from '../api/client'
import { dashboardApi } from '../api/dashboard'
import type { ScheduledMatchOut } from '../api/generated'
import { ErrorNotice, LoadState, SuccessNotice, useAction, useLoad, When } from '../components/common'
import { DataFreshness } from '../components/DataFreshness'
import { AllianceTeams, PageHeader } from '../dashboard/common'
import { CalibratedProbabilityView, OddsView } from '../dashboard/display'
import { strategyUnavailable } from '../dashboard/labels'
import { refusalInfo } from '../dashboard/refusals'
import { roleText } from '../dashboard/strategyModel'
import { OursMark } from '../team/OursMark'
import { useOurTeam } from '../team/ours'
import { OurEventsSwitch } from '../team/OurEventsSwitch'
import { useTeamEvents } from '../team/teamEvents'
import { matchLabel as dashboardMatchLabel, matchPath, teamPath } from '../dashboard/routing'
import { teamScouting, type Assignment } from '../auth/api'
import { useAuth } from '../auth/authState'
import { homeFor } from '../auth/roles'
import { EventChooser, EventName } from './EventChooser'
import { seasonOf, useEventName } from './events'
import { BLANK_FORM, loadScoutDraft, recentScoutDraft, saveScoutDraft } from './scoutDraft'

export function HomeRedirect() {
  const { ready, signedIn, role } = useAuth()
  if (!ready) return <p className="muted" role="status">Checking your sign-in…</p>
  return <Navigate to={signedIn ? homeFor(role) : '/auth/login'} replace />
}

/** The event a dashboard works on: the one chosen on the page, else the team's current event (Team > Settings > Our
 * events: pinned, happening now, next or most recent). Every member can read it, not only administrators. */
function useEventKey(first: string | null = null): [string, (key: string) => void, boolean, ReturnType<typeof useTeamEvents>] {
  const events = useTeamEvents()
  const [chosen, setChosen] = useState<string | null>(first)
  return [chosen ?? events.current_event_key ?? '', setChosen, events.loading, events]
}

/** Our events as one-tap buttons; any other event behind "Another event" (folded when the team has listed events).
 * Keyed by the event's year, so the chooser opens on the right year when the event changes from outside. */
function EventSection({ eventKey, onChange, events }: { eventKey: string; onChange: (key: string) => void;
  events: ReturnType<typeof useTeamEvents> }) {
  if (events.error) {
    return (
      <section className="card">
        <PartUnavailable what="your team's events" error={events.error} retry={events.reload} />
        <EventChooser value={eventKey} onChange={onChange} />
      </section>
    )
  }
  const chooser = <EventChooser key={seasonOf(eventKey) ?? 'none'} value={eventKey} onChange={onChange} />
  if (events.team_events.length === 0) {
    return (
      <section className="card">
        {chooser}
        <p className="muted small">An administrator can list the team&apos;s events in Team &gt; Settings.</p>
      </section>
    )
  }
  return (
    <section className="card event-switch">
      <OurEventsSwitch events={events} value={eventKey} onChange={onChange} />
      <details className="event-fold-inline">
        <summary>Another event</summary>
        {chooser}
      </details>
    </section>
  )
}

/** One part of a dashboard that could not be loaded: what is missing, why, and a way to try again. A part never just
 * disappears, because a missing plan then looks the same as no plan. */
function PartUnavailable({ what, error, retry }: { what: string; error: unknown; retry: () => Promise<void> }) {
  const code = error instanceof ApiRequestError ? error.code : ''
  const info = refusalInfo(code, error instanceof Error ? error.message : String(error))
  return (
    <div className="notice notice-warn" role="alert">
      <p><strong>Could not load {what}.</strong> {info.explanation}</p>
      <button type="button" className="secondary" onClick={() => void retry()}>Try again</button>
    </div>
  )
}

function matchLabel(match: { competition_level: string | null; set_number: number | null; match_number: number | null;
  match_key: string }): string {
  if (match.competition_level === 'qualification' && match.match_number) return `Qualification ${match.match_number}`
  return match.match_key.split('_').pop() ?? match.match_key
}

// --- drive team / strategy ---------------------------------------------------------------------------------------

export function DriveTeamDashboardPage() {
  const { can } = useAuth()
  const [eventKey, setEventKey, , teamEvents] = useEventKey()
  const eventName = useEventName(eventKey)
  const event = encodeURIComponent(eventKey)
  const tools = [
    { permission: 'event_analysis', title: 'Event analysis', text: 'Rankings, contenders and the event overview.',
      to: `/events/${event}` },
    { permission: 'match_predictions', title: 'Match predictions', text: 'Win probability for every match.',
      to: `/events/${event}?tab=matches` },
    { permission: 'team_analytics', title: 'Team comparisons', text: 'Compare the teams at this event.',
      to: `/events/${event}?tab=teams` },
    { permission: 'qualification_forecast', title: 'Qualification forecast', text: 'Projected final rankings.',
      to: `/events/${event}?tab=forecast` },
    { permission: 'alliance_selection', title: 'Live alliance selection',
      text: 'Record each pick as it happens; your picks update after every one.',
      to: `/alliance-selection/live?event=${event}` },
    { permission: 'strategy_tools', title: 'Strategy lab', text: 'Assess and compare match strategies.',
      to: `/events/${event}/strategy-lab` },
  ].filter((tool) => can(tool.permission))

  return (
    <div>
      <PageHeader title="Drive team" />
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
          {can('scouting_view') && <ScoutingSummaryCard eventKey={eventKey} />}
          {can('scouting_assign') && <AssignmentsCard eventKey={eventKey} />}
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
          <p className="small">AI recommendation · odds <OddsView odds={plan.data.recommended.odds} /></p>
        </div>
      )}
      {plan.error == null && plan.data && !plan.data.recommended && plan.data.unavailable_reasons.length > 0 && (
        <p className="small muted">No plan for this match: {strategyUnavailable(plan.data.unavailable_reasons).join(' ')}</p>
      )}
    </>
  )
}

function rating(score: number | null, agreement: number | null, insufficient: boolean, count: number) {
  if (insufficient || score === null) return <span className="muted">insufficient ({count} rating{count === 1 ? '' : 's'})</span>
  return <>{score.toFixed(1)} <span className="muted small">· agreement {agreement === null ? '—'
    : `${Math.round(agreement * 100)}%`} · {count} ratings</span></>
}

export function ScoutingSummaryCard({ eventKey }: { eventKey: string }) {
  const summary = useLoad(() => teamScouting.summary(eventKey), [eventKey])
  const eventName = useEventName(eventKey)
  return (
    <section className="card">
      <h2>Your team&apos;s scouting at {eventName}</h2>
      <p className="muted small">Only your own scouts&apos; reports, private to your team. Defense and feeding come only from
        what scouts recorded (median, 0–5); below two ratings a value is shown as insufficient, never estimated.</p>
      <LoadState loading={summary.loading} error={summary.error} />
      {summary.data && (summary.data.teams.length === 0 ? <p className="muted">No reports yet for this event.</p> : (
        <div className="table-scroll">
          <table>
            <thead><tr><th scope="col">Team</th><th scope="col">Reports</th><th scope="col">Defense</th>
              <th scope="col">Feeding</th></tr></thead>
            <tbody>
              {summary.data.teams.map((t) => (
                <tr key={t.team_number}>
                  <th scope="row"><Link to={teamPath(eventKey, t.team_number)}>{t.team_number}</Link></th>
                  <td>{t.reports} <span className="muted small">({t.scouts} scout{t.scouts === 1 ? '' : 's'})</span></td>
                  <td>{rating(t.profile.defense_score, t.profile.defense_agreement, t.profile.defense_insufficient_data,
                    t.profile.defense_observation_count)}</td>
                  <td>{rating(t.profile.feeding_score, t.profile.feeding_agreement, t.profile.feeding_insufficient_data,
                    t.profile.feeding_observation_count)}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      ))}
    </section>
  )
}

function useMatches(eventKey: string) {
  return useLoad(async () => (eventKey ? (await dashboardApi.eventMatches(eventKey, null)).matches : []), [eventKey])
}

function teamsOf(match: ScheduledMatchOut | undefined): { team: number; color: 'red' | 'blue' }[] {
  if (!match) return []
  return [...match.red_team_numbers.map((team) => ({ team, color: 'red' as const })),
    ...match.blue_team_numbers.map((team) => ({ team, color: 'blue' as const }))]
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

// --- scouter -------------------------------------------------------------------------------------------------------

const RATINGS = [0, 1, 2, 3, 4, 5]

export function ScoutingDashboardPage() {
  const { can, session } = useAuth()
  const [draft] = useState(() => recentScoutDraft(session.user?.id)) // a refresh reopens the event being scouted
  const [eventKey, setEventKey, , teamEvents] = useEventKey(draft?.eventKey ?? null)
  const mine = useLoad(() => teamScouting.assignments({ mine: true }), [])
  const history = useLoad(() => teamScouting.reports({ mine: true }), [])
  const [picked, setPicked] = useState<{ assignment: Assignment | null; count: number }>({ assignment: null, count: 0 })
  const instructions = teamEvents.scouting_instructions

  return (
    <div>
      <PageHeader title="Scouting" subtitle={session.user?.name} />
      {instructions && <div className="notice notice-info"><strong>From your team:</strong> {instructions}</div>}
      <section className="card">
        <h2>Your upcoming assignments</h2>
        <LoadState loading={mine.loading} error={mine.error} />
        {mine.data && (mine.data.length === 0 ? <p className="muted">No open assignments. You can still scout any match
          below.</p> : (
          <ul className="assignment-list">
            {mine.data.map((a) => (
              <li key={a.assignment_id}>
                <span><strong>{matchLabel(a)}</strong> at <EventName eventKey={a.event_key} /> · team {a.team_number}
                  {a.alliance_color && <span className={`alliance-${a.alliance_color}`}> ({a.alliance_color})</span>}
                  {a.scheduled_time && <> · <When value={a.scheduled_time} /></>}</span>
                <button type="button" onClick={() => {
                  setPicked((was) => ({ assignment: a, count: was.count + 1 }))
                  setEventKey(a.event_key)
                }}>Scout this</button>
              </li>
            ))}
          </ul>
        ))}
      </section>
      <EventSection eventKey={eventKey} onChange={(key) => {
        setEventKey(key)
        setPicked((was) => ({ assignment: null, count: was.count }))
      }} events={teamEvents} />
      {eventKey && can('scouting_submit') && (
        <ScoutingForm key={`${eventKey}:${picked.count}`} eventKey={eventKey} assignment={picked.assignment} onSubmitted={async () => {
          await Promise.all([mine.reload(), history.reload()])
        }} />
      )}
      {eventKey && can('team_info') && <EventTeamsCard eventKey={eventKey} />}
      <section className="card">
        <h2>Your submissions</h2>
        <LoadState loading={history.loading} error={history.error} />
        {history.data && (history.data.length === 0 ? <p className="muted">Nothing submitted yet.</p> : (
          <div className="table-scroll">
            <table>
              <thead><tr><th scope="col">When</th><th scope="col">Match</th><th scope="col">Team</th>
                <th scope="col">Defense</th><th scope="col">Feeding</th><th scope="col">Notes</th></tr></thead>
              <tbody>
                {history.data.map((r) => (
                  <tr key={r.report_id}><td><When value={r.submitted_at} /></td><td>{r.match_key}</td>
                    <td>{r.team_number}</td><td>{r.defense_rating ?? '—'}</td><td>{r.feeding_rating ?? '—'}</td>
                    <td className="small">{r.notes ?? ''}</td></tr>
                ))}
              </tbody>
            </table>
          </div>
        ))}
      </section>
    </div>
  )
}

function RatingField({ label, value, onChange }: { label: string; value: string; onChange: (v: string) => void }) {
  return (
    <label>{label}
      <select value={value} onChange={(e) => onChange(e.target.value)}>
        <option value="">Not observed</option>
        {RATINGS.map((r) => <option key={r} value={r}>{r}</option>)}
      </select>
    </label>
  )
}

export function ScoutingForm({ eventKey, assignment, onSubmitted }: { eventKey: string; assignment: Assignment | null;
  onSubmitted: () => Promise<void> }) {
  const { session } = useAuth()
  const matches = useMatches(eventKey)
  const action = useAction()
  const userId = session.user?.id
  // Mounted afresh for each event and each "Scout this". The draft is what was being entered before a refresh; for an
  // assignment it is used only if it is about the same robot in the same match.
  const [draft] = useState(() => {
    const kept = loadScoutDraft(userId, eventKey)
    if (!assignment) return kept
    return kept?.form.match === assignment.match_key && kept.form.team === String(assignment.team_number) ? kept : null
  })
  const [form, setForm] = useState(() => draft?.form ?? (assignment
    ? { ...BLANK_FORM, match: assignment.match_key, team: String(assignment.team_number) } : BLANK_FORM))
  const [restored, setRestored] = useState(draft !== null)
  const [assignmentId, setAssignmentId] = useState(assignment?.assignment_id ?? draft?.assignmentId ?? null)
  useEffect(() => { saveScoutDraft(userId, eventKey, form, assignmentId) }, [userId, eventKey, form, assignmentId])
  const change = (part: Partial<typeof form>) => {
    if ('match' in part || 'team' in part) setAssignmentId(null) // another robot: no longer the assigned one
    setForm({ ...form, ...part })
  }
  const clear = () => { setForm(BLANK_FORM); setAssignmentId(null); setRestored(false) }
  const match = useMemo(() => matches.data?.find((m) => m.match_key === form.match), [matches.data, form.match])
  const verified = session.workspace?.verification_status === 'verified'
  const problem = form.defense === '' && form.feeding === '' ? 'Rate defense, feeding, or both.' : null

  async function submit(event: FormEvent) {
    event.preventDefault()
    if (problem) return
    const ok = await action.run(() => teamScouting.submitReport({
      match_key: form.match, team_number: Number(form.team),
      defense_rating: form.defense === '' ? null : Number(form.defense),
      feeding_rating: form.feeding === '' ? null : Number(form.feeding),
      notes: form.notes.trim() || null,
      assignment_id: assignmentId,
    }), 'Report submitted. Thank you!')
    if (ok) { clear(); await onSubmitted() }
  }

  const eventName = useEventName(eventKey)

  return (
    <section className="card">
      <h2>Scouting form · {eventName}</h2>
      {!verified ? <p className="muted">Scouting opens once your team&apos;s workspace is verified.</p> : (
        <form onSubmit={submit} aria-label="Scouting report">
          {restored && <p className="notice notice-info" role="status">Your unfinished report was kept.{' '}
            <button type="button" className="link" onClick={clear}>Discard it</button></p>}
          <div className="form-grid">
            <label>Match
              <select value={form.match} required onChange={(e) => change({ match: e.target.value, team: '' })}>
                <option value="">Choose…</option>
                {(matches.data ?? []).map((m) => <option key={m.match_key} value={m.match_key}>{matchLabel(m)}</option>)}
              </select>
            </label>
            <label>Team
              <select value={form.team} required onChange={(e) => change({ team: e.target.value })}>
                <option value="">Choose…</option>
                {teamsOf(match).map(({ team, color }) => <option key={team} value={team}>{team} ({color})</option>)}
              </select>
            </label>
            <RatingField label="Defense (0–5)" value={form.defense} onChange={(v) => change({ defense: v })} />
            <RatingField label="Feeding (0–5)" value={form.feeding} onChange={(v) => change({ feeding: v })} />
          </div>
          <label>Notes<textarea rows={3} maxLength={2000} value={form.notes}
            onChange={(e) => change({ notes: e.target.value })} /></label>
          {form.match && problem && <p className="muted small">{problem}</p>}
          <LoadState loading={matches.loading} error={matches.error} />
          <ErrorNotice error={action.error} />
          <SuccessNotice message={action.message} />
          <div className="actions">
            <button type="submit" disabled={action.busy || !form.match || !form.team || Boolean(problem)}>
              Submit report</button>
            {form.match && <Link to={matchPath(form.match)}>Match details</Link>}
          </div>
        </form>
      )}
    </section>
  )
}

function EventTeamsCard({ eventKey }: { eventKey: string }) {
  const teams = useLoad(() => dashboardApi.eventTeams(eventKey), [eventKey])
  const eventName = useEventName(eventKey)
  return (
    <section className="card">
      <h2>Teams at {eventName}</h2>
      <LoadState loading={teams.loading} error={teams.error} />
      {teams.data && (
        <ul className="team-chips">
          {teams.data.teams.map((t) => <li key={t.team_number}><span className="team-chip">{t.team_number}</span>
            {t.name && <span className="muted small"> {t.name}</span>}</li>)}
        </ul>
      )}
    </section>
  )
}
