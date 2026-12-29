// Pit scouting: which robots still need a visit, the team's pit questions, notes and photos. Everything goes through the
// outbox, so it works in a building without Wi-Fi.

import { useState, type ChangeEvent, type FormEvent } from 'react'

import { dashboardApi } from '../api/dashboard'
import { ErrorNotice, LoadState, SuccessNotice, useAction, useLoad } from '../components/common'
import { teamScouting, type PitProgress, type ScoutingFormVersion } from '../auth/api'
import { useEventName } from './events'
import { submit, type OutboxEntry } from './outbox'
import { smallPhoto } from './photo'
import { missingAnswer, toAnswers, type Answers } from './answers'
import { QuestionFields } from './Questions'

const SAVED_HERE = 'Saved on this phone. It sends itself when there is a connection.'

/** Done, counting what still waits on this phone. */
function doneTeams(progress: PitProgress | null, waiting: OutboxEntry[], eventKey: string) {
  const done = new Map((progress?.teams ?? []).map((t) => [t.team_number, { reports: t.reports, photos: t.photos }]))
  for (const entry of waiting) {
    if (entry.eventKey !== eventKey || entry.refused || entry.kind === 'report') continue
    const was = done.get(entry.body.team_number) ?? { reports: 0, photos: 0 }
    done.set(entry.body.team_number, entry.kind === 'pit' ? { ...was, reports: was.reports + 1 } : { ...was, photos: was.photos + 1 })
  }
  return done
}

export function PitScouting({ eventKey, userId, form, waiting }: { eventKey: string; userId: number;
  form: ScoutingFormVersion; waiting: OutboxEntry[] }) {
  const roster = useLoad(async () => (await dashboardApi.eventTeams(eventKey)).teams, [eventKey])
  const progress = useLoad(() => teamScouting.pits(eventKey), [eventKey, waiting.length])
  const eventName = useEventName(eventKey)
  const [team, setTeam] = useState('')
  const done = doneTeams(progress.data, waiting, eventKey)
  const number = Number(team)
  const chosen = Number.isInteger(number) && number > 0 ? number : null
  const visited = (roster.data ?? []).filter((t) => (done.get(t.team_number)?.reports ?? 0) > 0).length
  return (
    <>
      <section className="card">
        <h2>Pit scouting · {eventName}</h2>
        <LoadState loading={roster.loading} error={roster.error} />
        {roster.data && roster.data.length === 0 && <p className="muted">The team list appears once the match schedule is out.
          Until then, type a team number.</p>}
        {roster.data && roster.data.length > 0 && (
          <>
            <p className="small muted">{visited} of {roster.data.length} robots have a pit report. Tap a team to scout it.</p>
            <ul className="pit-teams" aria-label="Teams">
              {roster.data.map((t) => {
                const state = done.get(t.team_number)
                return (
                  <li key={t.team_number}>
                    <button type="button" className="secondary" aria-pressed={chosen === t.team_number}
                      onClick={() => setTeam(String(t.team_number))}>{t.team_number}
                      {state && state.reports > 0 && <span className="small"> ✓<span className="visually-hidden"> has a report</span></span>}
                    </button>
                  </li>
                )
              })}
            </ul>
          </>
        )}
        <label className="short-field">Team number
          <input type="number" inputMode="numeric" min={1} value={team} onChange={(e) => setTeam(e.target.value)} /></label>
      </section>
      {chosen !== null && <PitForm key={`${eventKey}:${chosen}`} eventKey={eventKey} userId={userId} team={chosen} form={form}
        done={done.get(chosen)} />}
    </>
  )
}

function PitForm({ eventKey, userId, team, form, done }: { eventKey: string; userId: number; team: number;
  form: ScoutingFormVersion; done: { reports: number; photos: number } | undefined }) {
  const [answers, setAnswers] = useState<Answers>({})
  const [notes, setNotes] = useState('')
  const [message, setMessage] = useState<string | null>(null)
  const report = useAction()
  const photo = useAction()
  const given = toAnswers(form.questions, answers)
  const empty = Object.keys(given).length === 0 && !notes.trim()
  const problem = empty ? 'Answer a question or write a note.' : missingAnswer(form.questions, answers)
  const entry = { userId, eventKey, label: `team ${team}` }

  async function send(event: FormEvent) {
    event.preventDefault()
    if (problem) return
    setMessage(null)
    const ok = await report.run(async () => {
      const fate = await submit({ ...entry, kind: 'pit', body: { event_key: eventKey, team_number: team, form_id: form.form_id,
        answers: given, notes: notes.trim() || null } })
      if (fate instanceof Error) throw fate
      setMessage(fate === 'sent' ? 'Pit report submitted. Thank you!' : SAVED_HERE)
    })
    if (ok) { setAnswers({}); setNotes('') }
  }

  async function addPhoto(event: ChangeEvent<HTMLInputElement>) {
    const files = [...(event.target.files ?? [])]
    event.target.value = '' // the same photo can be chosen again
    setMessage(null)
    for (const file of files) {
      const ok = await photo.run(async () => {
        const fate = await submit({ ...entry, kind: 'photo', body: { event_key: eventKey, team_number: team,
          image_base64: await smallPhoto(file) } })
        if (fate instanceof Error) throw fate
        setMessage(fate === 'sent' ? 'Photo added.' : SAVED_HERE)
      })
      if (!ok) return
    }
  }

  return (
    <section className="card">
      <h2>Team {team}</h2>
      {done && <p className="small muted">Already recorded: {done.reports} report{done.reports === 1 ? '' : 's'} and{' '}
        {done.photos} photo{done.photos === 1 ? '' : 's'}. The newest report is the one shown.</p>}
      <label className="photo-field">Photos of the robot
        <input type="file" accept="image/*" multiple disabled={photo.busy} onChange={(e) => void addPhoto(e)} /></label>
      {photo.busy && <p className="loading" role="status">Adding the photo…</p>}
      <ErrorNotice error={photo.error} />
      <form onSubmit={(e) => void send(e)} aria-label="Pit report">
        <div className="form-grid"><QuestionFields questions={form.questions} answers={answers} onChange={setAnswers} /></div>
        <label>Notes<textarea rows={3} maxLength={2000} value={notes} onChange={(e) => setNotes(e.target.value)} /></label>
        <ErrorNotice error={report.error} />
        <SuccessNotice message={message} />
        {!empty && problem && <p className="muted small">{problem}</p>}
        <div className="actions"><button type="submit" disabled={report.busy || Boolean(problem)}>Submit pit report</button></div>
      </form>
    </section>
  )
}
