// The team's own questions on a scouting form, and how their answers read afterwards.

import type { Answer, AnswerSummary, ScoutingQuestion, StoredAnswer } from '../auth/api'
import type { Answers } from './answers'

function Counter({ question, value, onChange }: { question: ScoutingQuestion; value: string; onChange: (v: string) => void }) {
  const id = `question-${question.id}`
  const step = (by: number) => onChange(String(Math.max(0, (Number(value) || 0) + by)))
  return (
    <div className="counter-field">
      <label htmlFor={id}>{question.label}{question.required && ' (required)'}</label>
      <div className="counter">
        <button type="button" className="secondary" aria-label={`One less: ${question.label}`} onClick={() => step(-1)}>−</button>
        <input id={id} type="number" inputMode="decimal" min={0} max={9999} step="any" value={value}
          onChange={(e) => onChange(e.target.value)} />
        <button type="button" className="secondary" aria-label={`One more: ${question.label}`} onClick={() => step(1)}>+</button>
      </div>
    </div>
  )
}

export function QuestionFields({ questions, answers, onChange }: { questions: ScoutingQuestion[]; answers: Answers;
  onChange: (answers: Answers) => void }) {
  return questions.map((q) => {
    const value = answers[q.id] ?? ''
    const set = (v: string) => onChange({ ...answers, [q.id]: v })
    if (q.type === 'number') return <Counter key={q.id} question={q} value={value} onChange={set} />
    const label = `${q.label}${q.type === 'rating' ? ' (0–5)' : ''}${q.required ? ' (required)' : ''}`
    if (q.type === 'text') {
      return <label key={q.id}>{label}<input maxLength={500} value={value} onChange={(e) => set(e.target.value)} /></label>
    }
    const options = q.type === 'rating' ? ['0', '1', '2', '3', '4', '5'] : q.type === 'yes_no' ? ['yes', 'no'] : q.options ?? []
    return (
      <label key={q.id}>{label}
        <select value={value} onChange={(e) => set(e.target.value)}>
          <option value="">Not observed</option>
          {options.map((o) => <option key={o} value={o}>{q.type === 'yes_no' ? (o === 'yes' ? 'Yes' : 'No') : o}</option>)}
        </select>
      </label>
    )
  })
}

const say = (value: Answer) => (value === true ? 'Yes' : value === false ? 'No' : String(value))

export function AnswerList({ answers }: { answers: StoredAnswer[] }) {
  if (answers.length === 0) return null
  return (
    <dl className="facts small">
      {answers.map((a) => <div key={a.id} className="fact-row"><dt>{a.label}</dt><dd>{say(a.value)}</dd></div>)}
    </dl>
  )
}

/** Averages and counts over a team's reports, always with how many scouts' reports they come from. */
export function AnswerSummaries({ answers }: { answers: AnswerSummary[] }) {
  if (answers.length === 0) return null
  return (
    <dl className="facts small">
      {answers.map((a) => (
        <div key={`${a.id}:${a.type}`} className="fact-row"><dt>{a.label}</dt>
          <dd>{a.counts ? a.counts.map((c) => `${say(c.value)} ${c.count}`).join(' · ')
            : <>average <strong>{a.average}</strong> · highest {a.highest}</>}
          <span className="muted"> · {a.answers} report{a.answers === 1 ? '' : 's'}</span></dd></div>
      ))}
    </dl>
  )
}
