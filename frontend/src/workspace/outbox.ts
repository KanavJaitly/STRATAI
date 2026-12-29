// Scouting that waits on this phone until StratAI has it (2026-12-29). Every report, pit report and photo goes in here
// first and leaves only when the server has stored it, so a dead connection, a closed tab or an empty battery loses
// nothing. Each carries an id made here; the server stores an id once, so sending again after a lost answer is safe.
//
// Kept in IndexedDB (photos do not fit in localStorage). Entries belong to the member who made them and are sent only
// while that member is signed in; they outlive a sign-out, because they exist nowhere else yet.

import { ApiRequestError } from '../api/http'
import { teamScouting, type PhotoBody, type PitReportBody, type ReportBody } from '../auth/api'

export type OutboxEntry = { id: string; userId: number; at: number; label: string; eventKey: string
  /** Why the server refused it; it then waits for the scout to try again or delete it. */
  refused?: string } & (
  | { kind: 'report'; body: ReportBody } | { kind: 'pit'; body: PitReportBody } | { kind: 'photo'; body: PhotoBody })
type NewEntry = OutboxEntry extends infer E ? E extends OutboxEntry ? Omit<E, 'id' | 'at' | 'refused'> : never : never

/** What became of an entry: stored by the server, waiting for a connection, or refused with a reason. */
export type SendResult = 'sent' | 'waiting' | ApiRequestError

const DATABASE = 'stratai-outbox'
const STORE = 'entries'
const SEND_TIMEOUT_MS = 45_000
export const OUTBOX_EVENT = 'stratai:outbox'

function run<T>(mode: IDBTransactionMode, work: (store: IDBObjectStore) => IDBRequest<T>): Promise<T> {
  return new Promise((resolve, reject) => {
    const opening = indexedDB.open(DATABASE, 1)
    opening.onupgradeneeded = () => opening.result.createObjectStore(STORE, { keyPath: 'id' })
    opening.onerror = () => reject(opening.error ?? new Error('This browser does not allow saving.'))
    opening.onsuccess = () => {
      const db = opening.result
      const transaction = db.transaction(STORE, mode)
      const request = work(transaction.objectStore(STORE))
      transaction.oncomplete = () => { db.close(); resolve(request.result) } // only now is it on disk
      transaction.onabort = transaction.onerror = () => { db.close(); reject(transaction.error ?? new Error('Not saved.')) }
    }
  })
}

const announce = () => window.dispatchEvent(new Event(OUTBOX_EVENT))

/** The member's waiting entries, oldest first. */
export async function waiting(userId: number): Promise<OutboxEntry[]> {
  const all = await run<OutboxEntry[]>('readonly', (store) => store.getAll() as IDBRequest<OutboxEntry[]>)
  return all.filter((e) => e.userId === userId).sort((a, b) => a.at - b.at)
}

export async function discard(id: string): Promise<void> {
  await run('readwrite', (store) => store.delete(id))
  announce()
}

function post(entry: OutboxEntry): Promise<unknown> {
  if (entry.kind === 'report') return teamScouting.submitReport({ ...entry.body, client_id: entry.id }, SEND_TIMEOUT_MS)
  if (entry.kind === 'pit') return teamScouting.submitPit({ ...entry.body, client_id: entry.id }, SEND_TIMEOUT_MS)
  return teamScouting.addPhoto({ ...entry.body, client_id: entry.id }, SEND_TIMEOUT_MS)
}

/** A failure that says nothing about the entry: no connection, a server error, a rate limit or an ended session. */
function temporary(error: unknown): boolean {
  if (!(error instanceof ApiRequestError)) return true
  return error.status === 0 || error.status >= 500 || [401, 408, 429].includes(error.status)
}

let sending: Promise<void> | null = null

async function sendAll(userId: number, retry?: string): Promise<void> {
  for (const entry of await waiting(userId)) {
    if (entry.refused && entry.id !== retry) continue
    try {
      await post(entry)
    } catch (caught) {
      // A 2xx whose body could not be read is stored: the next try gets the same answer again, and is safe.
      if (temporary(caught) || (caught instanceof ApiRequestError && caught.status < 300)) return
      await run('readwrite', (store) => store.put({ ...entry, refused: (caught as ApiRequestError).message }))
      announce()
      continue
    }
    await discard(entry.id)
  }
}

/** Sends what is waiting, oldest first, stopping at the first sign of no connection. One run at a time. */
export async function sendWaiting(userId: number, retry?: string): Promise<void> {
  while (sending) await sending
  sending = sendAll(userId, retry).finally(() => { sending = null })
  await sending
}

/** Saves an entry on this phone, then tries to send it. Resolves as soon as its fate is known, or after `patience` with
 * 'waiting' while sending goes on behind it. Rejects only when this browser cannot save and the server cannot be asked. */
export async function submit(entry: NewEntry, patience = 6000): Promise<SendResult> {
  const saved = { ...entry, id: crypto.randomUUID(), at: Date.now() } as OutboxEntry
  try {
    await run('readwrite', (store) => store.put(saved))
  } catch {
    await post(saved) // private browsing: nothing can be kept here, so it goes straight to the server or fails visibly
    return 'sent'
  }
  announce()
  let answered = false // whoever submitted has moved on after `patience`; a later refusal then stays in the list
  const fate = sendWaiting(saved.userId).then(async (): Promise<SendResult> => {
    const left = (await waiting(saved.userId)).find((e) => e.id === saved.id)
    if (!left) return 'sent'
    if (!left.refused || answered) return 'waiting'
    await discard(left.id) // the form still holds it, and shows why
    return new ApiRequestError('refused', left.refused, 422, null)
  })
  const late = new Promise<SendResult>((resolve) => { window.setTimeout(() => { answered = true; resolve('waiting') }, patience) })
  return Promise.race([fate, late])
}
