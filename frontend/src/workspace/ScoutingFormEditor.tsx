// Team > Scouting form: the administrator's editor for the questions scouts answer, for matches and for pits.

import { useState } from 'react'

import { teamScouting, type ScoutingFormVersion, type ScoutingQuestion } from '../auth/api'
import { ErrorNotice, LoadState, SuccessNotice, useAction, useLoad } from '../components/common'

type Kind = 'match' | 'pit'
/** A question being edited. `key` is this page's own; `id` is there once the question has been saved. */
interface Draft { key: number; id?: string; label: string; type: ScoutingQuestion['type']; required: boolean; options: string }

const TYPE_LABEL: Record<ScoutingQuestion['type'], string> = { number: 'Count (number)', rating: 'Rating 0–5',
  yes_no: 'Yes or no', choice: 'Pick one from a list', text: 'Short text' }

/** The ratings the skills graph reads, known by id (workspaces/scouting_forms.py SKILL_QUESTIONS). */
const SKILL_RATINGS = [{ id: 'auto_rating', label: 'Autonomous' }, { id: 'endgame_rating', label: 'Endgame' }]

let nextKey = 0
const toDraft = (q: ScoutingQuestion): Draft => ({ key: nextKey++, id: q.id, label: q.label, type: q.type, required: q.required,
  options: (q.options ?? []).join(', ') })

export function ScoutingFormTab() {
  const forms = useLoad(() => teamScouting.forms(), [])
  const [saved, setSaved] = useState<string | null>(null)
  return (
    <>
      <LoadState loading={forms.loading && !forms.data} error={forms.error} />
      <SuccessNotice message={saved} />
      {forms.data && (['match', 'pit'] as const).map((kind) => (
        <Editor key={`${kind}:${forms.data![kind].form_id}`} kind={kind} saved={forms.data![kind]}
          onChange={() => setSaved(null)} onSaved={async (message) => { setSaved(message); await forms.reload() }} />
      ))}
    </>
  )
}

function Editor({ kind, saved, onChange, onSaved }: { kind: Kind; saved: ScoutingFormVersion; onChange: () => void;
  onSaved: (message: string) => Promise<void> }) {
  const [questions, setQuestions] = useState(() => saved.questions.map(toDraft))
  const [changed, setChanged] = useState(false)
  const action = useAction()
  const title = kind === 'match' ? 'Match form' : 'Pit form'
  const edit = (next: Draft[]) => { setQuestions(next); setChanged(true); onChange() }
  const change = (key: number, part: Partial<Draft>) => edit(questions.map((q) => (q.key === key ? { ...q, ...part } : q)))
  const missing = kind === 'match' ? SKILL_RATINGS.filter((r) => !questions.some((q) => q.id === r.id)) : []
  const move = (index: number, by: number) => {
    const next = [...questions]
    next.splice(index + by, 0, ...next.splice(index, 1))
    edit(next)
  }
  // Reloading gives the saved form a new id, which opens this editor afresh with what the server stored.
  const save = async () => {
    const ok = await action.run(() => teamScouting.saveForm({ kind, based_on: saved.form_id, questions: questions.map((q) => ({
      ...(q.id ? { id: q.id } : {}), label: q.label, type: q.type, required: q.required,
      ...(q.type === 'choice' ? { options: q.options.split(',').map((o) => o.trim()).filter(Boolean) } : {}) })) }))
    if (ok) { setChanged(false); await onSaved(`${title} saved. Scouts get it the next time they open the scouting page.`) }
  }
  return (
    <section className="card" aria-labelledby={`form-${kind}`}>
      <h2 id={`form-${kind}`}>{title}</h2>
      <p className="small muted">{kind === 'match'
        ? 'Every match report has defense, feeding and notes. Add what matters in this year’s game, such as pieces scored or climbing.'
        : 'What scouts ask in the pits. Notes and photos are always there.'} Reports already sent keep their answers when you change this.</p>
      {questions.length === 0 && <p className="muted">No extra questions yet.</p>}
      <ol className="question-editor">
        {questions.map((q, i) => (
          <li key={q.key}>
            <div className="form-row">
              <label className="grow">Question {i + 1}
                <input value={q.label} maxLength={120} onChange={(e) => change(q.key, { label: e.target.value })} /></label>
              <label>Answer
                {/* A saved question keeps its type: its old answers would no longer fit. Delete it and add a new one. */}
                <select value={q.type} disabled={q.id !== undefined} onChange={(e) => change(q.key, { type: e.target.value as Draft['type'] })}>
                  {Object.entries(TYPE_LABEL).map(([type, label]) => <option key={type} value={type}>{label}</option>)}
                </select></label>
              {q.type === 'choice' && <label className="grow">Options, separated by commas
                <input value={q.options} placeholder="Left, Middle, Right" onChange={(e) => change(q.key, { options: e.target.value })} /></label>}
            </div>
            <div className="actions">
              <label className="inline"><input type="checkbox" checked={q.required}
                onChange={(e) => change(q.key, { required: e.target.checked })} />Must be answered</label>
              <button type="button" className="link" disabled={i === 0} aria-label={`Move question ${i + 1} up`} onClick={() => move(i, -1)}>Up</button>
              <button type="button" className="link" disabled={i === questions.length - 1} aria-label={`Move question ${i + 1} down`}
                onClick={() => move(i, 1)}>Down</button>
              <button type="button" className="link danger" aria-label={`Delete question ${i + 1}`}
                onClick={() => edit(questions.filter((x) => x.key !== q.key))}>Delete</button>
            </div>
          </li>
        ))}
      </ol>
      {missing.length > 0 && (
        <p className="small">The skills graph needs an auto and an endgame rating.{' '}
          <button type="button" className="link" onClick={() => edit([...missing.map((r) => ({ key: nextKey++, ...r, type: 'rating' as const,
            required: false, options: '' })), ...questions])}>Add the missing rating{missing.length === 1 ? '' : 's'}</button></p>
      )}
      <ErrorNotice error={action.error} />
      <div className="actions">
        <button type="button" className="secondary" disabled={questions.length >= 30} onClick={() => edit([...questions,
          { key: nextKey++, label: '', type: 'number', required: false, options: '' }])}>Add a question</button>
        <button type="button" disabled={action.busy || !changed || questions.some((q) => !q.label.trim())}
          onClick={() => void save()}>Save {title.toLowerCase()}</button>
        {changed && <span className="muted small">Unsaved changes</span>}
      </div>
    </section>
  )
}
