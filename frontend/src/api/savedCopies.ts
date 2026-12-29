// The page's side of public/sw.js: whether what is shown came from this device because the server could not be reached.

const SAVED_AT = 'X-StratAI-Saved-At'
export const SAVED_COPY_EVENT = 'stratai:saved-copy'

/** The oldest saved copy read since the page was loaded, and whether the server has answered since. */
export interface SavedCopy { from: string; back: boolean }
let shown: SavedCopy | null = null

/** Notes an answer to a read, live or saved (public/sw.js marks a saved one). */
export function noteAnswer(response: Response): void {
  const savedAt = response.headers.get(SAVED_AT)
  if (!savedAt && !shown) return
  const next = savedAt ? { from: shown && shown.from < savedAt ? shown.from : savedAt, back: false }
    : { from: shown!.from, back: true }
  if (shown?.from === next.from && shown.back === next.back) return
  shown = next
  window.dispatchEvent(new Event(SAVED_COPY_EVENT))
}

export function savedCopy(): SavedCopy | null {
  return shown
}

/** Deletes every saved answer: at sign-in and sign-out, because the next person at this device may be someone else. */
export async function forgetSavedCopies(): Promise<void> {
  shown = null
  window.dispatchEvent(new Event(SAVED_COPY_EVENT))
  try {
    await window.caches?.delete('stratai-data')
  } catch { /* storage refused: nothing was saved either */ }
}
