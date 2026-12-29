// A half-filled scouting report, kept in this browser so a refresh or a phone closing the tab does not lose it. One per
// member and event; removed when the report is submitted or discarded, and all of them at sign-out (shared devices).

export interface ScoutForm { match: string; team: string; defense: string; feeding: string; notes: string
  /** To the team's own questions, by question id (Questions.tsx). */
  answers: Record<string, string> }
export interface ScoutDraft { eventKey: string; form: ScoutForm; assignmentId: number | null; at: number }

export const BLANK_FORM: ScoutForm = { match: '', team: '', defense: '', feeding: '', notes: '', answers: {} }
const PREFIX = 'stratai.scoutDraft.'
const FIELDS = ['match', 'team', 'defense', 'feeding', 'notes'] as const
const keyOf = (userId: number, eventKey: string) => `${PREFIX}${userId}.${eventKey}`

/** Browser storage can be unavailable or full; the form then behaves as it did before drafts existed. */
function quietly<T>(work: () => T, otherwise: T): T {
  try {
    return work()
  } catch {
    return otherwise
  }
}

function keys(prefix: string): string[] {
  return Array.from({ length: window.localStorage.length }, (_, i) => window.localStorage.key(i) ?? '')
    .filter((key) => key.startsWith(prefix))
}

function read(key: string): ScoutDraft | null {
  const found = JSON.parse(window.localStorage.getItem(key) ?? 'null') as ScoutDraft | null
  const usable = found && typeof found.eventKey === 'string' && FIELDS.every((f) => typeof found.form?.[f] === 'string')
  return usable ? { ...found, form: { ...found.form, answers: found.form.answers ?? {} } } : null
}

export function loadScoutDraft(userId: number | undefined, eventKey: string): ScoutDraft | null {
  return userId === undefined ? null : quietly(() => read(keyOf(userId, eventKey)), null)
}

/** An older draft no longer decides which event the scouting page opens on; it is still there when its event is chosen. */
const RECENT_MS = 12 * 3_600_000

/** The member's most recent draft at any event, so the scouting page opens where they were. */
export function recentScoutDraft(userId: number | undefined): ScoutDraft | null {
  if (userId === undefined) return null
  return quietly(() => keys(`${PREFIX}${userId}.`).map(read).filter((d) => d !== null)
    .filter((d) => Date.now() - d.at < RECENT_MS).sort((a, b) => b.at - a.at)[0] ?? null, null)
}

/** Keeps the form, or removes the draft once the form is blank again. */
export function saveScoutDraft(userId: number | undefined, eventKey: string, form: ScoutForm,
  assignmentId: number | null): void {
  if (userId === undefined) return
  quietly(() => {
    if (FIELDS.every((f) => form[f] === '') && Object.values(form.answers).every((a) => a === '')) window.localStorage.removeItem(keyOf(userId, eventKey))
    else window.localStorage.setItem(keyOf(userId, eventKey),
      JSON.stringify({ eventKey, form, assignmentId, at: Date.now() } satisfies ScoutDraft))
  }, undefined)
}

export function clearScoutDrafts(): void {
  quietly(() => keys(PREFIX).forEach((key) => window.localStorage.removeItem(key)), undefined)
}
