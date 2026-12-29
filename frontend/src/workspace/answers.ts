// Answers to the team's own scouting questions: what is typed into a form, and what is sent.

import type { Answer, ScoutingQuestion } from '../auth/api'

/** What is entered so far, by question id. Everything is text, as in the form's own fields; '' is not answered. */
export type Answers = Record<string, string>

export function toAnswer(question: ScoutingQuestion, entered: string | undefined): Answer | null {
  if (entered === undefined || entered.trim() === '') return null
  if (question.type === 'number' || question.type === 'rating') return Number(entered)
  if (question.type === 'yes_no') return entered === 'yes'
  return entered
}

/** The answers the server gets: only to questions on this form, whatever an older draft holds. */
export function toAnswers(questions: ScoutingQuestion[], entered: Answers): Record<string, Answer> {
  return Object.fromEntries(questions.flatMap((q) => {
    const answer = toAnswer(q, entered[q.id])
    return answer === null ? [] : [[q.id, answer]]
  }))
}

export function missingAnswer(questions: ScoutingQuestion[], entered: Answers): string | null {
  const missing = questions.find((q) => q.required && toAnswer(q, entered[q.id]) === null)
  return missing ? `“${missing.label}” needs an answer.` : null
}
