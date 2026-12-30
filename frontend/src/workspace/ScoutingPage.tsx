// The scouting page: the scout's assignments, the match form (defense, feeding, the team's own questions, notes), pit
// scouting, and what they sent. Reports go through the outbox (outbox.ts), so scouting works without a connection.

import { useEffect, useMemo, useState, type FormEvent } from 'react'
import { Link } from 'react-router-dom'

import { dashboardApi } from '../api/dashboard'
import { teamScouting, type Assignment, type ScoutingFormVersion } from '../auth/api'
import { useAuth } from '../auth/authState'
import { ErrorNotice, LoadState, SuccessNotice, useAction, useLoad, When } from '../components/common'
import { PageHeader, TabPanel, Tabs } from '../dashboard/common'
import { matchNameFromKey, matchPath } from '../dashboard/routing'
import { useTab } from '../dashboard/useTab'
import { EventName } from './EventChooser'
import { matchLabel, teamsOf, useEventKey, useMatches } from './eventData'
import { EventSection, PartUnavailable } from './EventParts'
import { useEventName } from './events'
import { submit as sendReport } from './outbox'
import { OutboxCard } from './OutboxCard'
import { PitScouting } from './PitScouting'
import { missingAnswer, toAnswers } from './answers'
import { AnswerList, QuestionFields } from './Questions'
import { BLANK_FORM, loadScoutDraft, recentScoutDraft, saveScoutDraft } from './scoutDraft'
import { useOutbox } from './useOutbox'

const TABS = [{ id: 'matches', label: 'Matches' }, { id: 'pits', label: 'Pits' }]
/** When the team's questions cannot be read, defense, feeding and notes still can be sent. */
const NO_QUESTIONS: ScoutingFormVersion = { form_id: null, questions: [] }
const RATINGS = [0, 1, 2, 3, 4, 5]

const RECENT = 10 // a season of reports would make the page dozens of screens long

export function ScoutingDashboardPage() {
  const { can, session } = useAuth()
  const userId = session.user?.id
  const [tab, selectTab] = useTab(TABS)
  const outbox = useOutbox(userId)
  const forms = useLoad(() => teamScouting.forms(), [])
  const [draft] = useState(() => recentScoutDraft(userId)) // a refresh reopens the event being scouted
  const [eventKey, setEventKey, , teamEvents] = useEventKey(draft?.eventKey ?? null)
  const mine = useLoad(() => teamScouting.assignments({ mine: true }), [])
  const history = useLoad(() => teamScouting.reports({ mine: true }), [outbox.entries.length]) // again when one was sent
  const [showAll, setShowAll] = useState(false)
  const [picked, setPicked] = useState<{ assignment: Assignment | null; count: number }>({ assignment: null, count: 0 })
  const instructions = teamEvents.scouting_instructions
  const verified = session.workspace?.verification_status === 'verified'

  return (
    <div>
      <PageHeader title="Scouting" subtitle={session.user?.name} />
      <OutboxCard outbox={outbox} />
      {instructions && <div className="notice notice-info"><strong>From your team:</strong> {instructions}</div>}
      <EventSection eventKey={eventKey} onChange={(key) => {
        setEventKey(key)
        setPicked((was) => ({ assignment: null, count: was.count }))
      }} events={teamEvents} />
      {forms.error != null && <PartUnavailable what="your team's scouting questions" error={forms.error} retry={forms.reload} />}
      {can('scouting_submit') && <Tabs tabs={TABS} active={tab} onSelect={selectTab} label="What to scout" />}
      {tab === 'pits' && can('scouting_submit') ? (
        <TabPanel id="pits">
          {!verified ? <p className="muted">Scouting opens once your team&apos;s workspace is verified.</p>
            : eventKey && userId !== undefined && forms.data && <PitScouting key={eventKey} eventKey={eventKey} userId={userId}
              form={forms.data.pit} waiting={outbox.entries} />}
        </TabPanel>
      ) : <TabPanel id="matches">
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
      {eventKey && can('scouting_submit') && (forms.data || forms.error != null) && (
        <ScoutingForm key={`${eventKey}:${picked.count}`} eventKey={eventKey} questions={forms.data?.match ?? NO_QUESTIONS}
          assignment={picked.assignment} onSubmitted={async () => {
          await Promise.all([mine.reload(), history.reload()])
        }} />
      )}
      {eventKey && can('team_info') && <EventTeamsCard eventKey={eventKey} />}
      <section className="card">
        <h2>Your submissions</h2>
        <LoadState loading={history.loading} error={history.error} />
        {history.data && (history.data.length === 0 ? <p className="muted">Nothing submitted yet.</p> : (
          <div className="table-scroll">
            <table className="grid compact">
              <thead><tr><th scope="col">When</th><th scope="col">Match</th><th scope="col">Team</th>
                <th scope="col">Defense</th><th scope="col">Feeding</th><th scope="col">Answers</th><th scope="col">Notes</th></tr></thead>
              <tbody>
                {(showAll ? history.data : history.data.slice(0, RECENT)).map((r) => (
                  <tr key={r.report_id}><td><When value={r.submitted_at} /></td><td className="nowrap">{matchNameFromKey(r.match_key)}</td>
                    <td>{r.team_number}</td><td>{r.defense_rating ?? '—'}</td><td>{r.feeding_rating ?? '—'}</td>
                    <td><AnswerList answers={r.answers} /></td><td className="small">{r.notes ?? ''}</td></tr>
                ))}
              </tbody>
            </table>
            {!showAll && history.data.length > RECENT && <button type="button" className="secondary" onClick={() => setShowAll(true)}>
              Show all {history.data.length}</button>}
          </div>
        ))}
      </section>
      </TabPanel>}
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

export function ScoutingForm({ eventKey, questions: version, assignment, onSubmitted }: { eventKey: string;
  questions: ScoutingFormVersion; assignment: Assignment | null; onSubmitted: () => Promise<void> }) {
  const { session } = useAuth()
  const matches = useMatches(eventKey)
  const action = useAction()
  const [message, setMessage] = useState<string | null>(null)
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
  const questions = version.questions
  const answers = toAnswers(questions, form.answers)
  const problem = form.defense === '' && form.feeding === '' && Object.keys(answers).length === 0
    ? (questions.length ? 'Rate defense or feeding, or answer a question.' : 'Rate defense, feeding, or both.')
    : missingAnswer(questions, form.answers)

  async function submit(event: FormEvent) {
    event.preventDefault()
    if (problem) return
    if (userId === undefined) return
    setMessage(null)
    const ok = await action.run(async () => {
      const fate = await sendReport({ kind: 'report', userId, eventKey,
        label: `${match ? matchLabel(match) : form.match}, team ${form.team}`, body: {
          match_key: form.match, team_number: Number(form.team),
          defense_rating: form.defense === '' ? null : Number(form.defense),
          feeding_rating: form.feeding === '' ? null : Number(form.feeding),
          form_id: version.form_id, answers, notes: form.notes.trim() || null, assignment_id: assignmentId } })
      if (fate instanceof Error) throw fate
      setMessage(fate === 'sent' ? 'Report submitted. Thank you!'
        : 'Saved on this phone. It sends itself when there is a connection.')
    })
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
            <QuestionFields questions={questions} answers={form.answers} onChange={(a) => change({ answers: a })} />
          </div>
          <label>Notes<textarea rows={3} maxLength={2000} value={form.notes}
            onChange={(e) => change({ notes: e.target.value })} /></label>
          {form.match && problem && <p className="muted small">{problem}</p>}
          <LoadState loading={matches.loading} error={matches.error} />
          <ErrorNotice error={action.error} />
          <SuccessNotice message={message} />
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
