import { useEffect, useState } from 'react'

import { discard, OUTBOX_EVENT, sendWaiting, waiting, type OutboxEntry } from './outbox'

const RETRY_MS = 30_000

/** The member's reports still waiting on this phone, sent whenever a connection may be back. onSent runs when the
 * number waiting goes down, so a page can read its lists again. */
export function useOutbox(userId: number | undefined): { entries: OutboxEntry[]; busy: boolean;
  retry: (id?: string) => Promise<void>; remove: (id: string) => Promise<void> } {
  const [entries, setEntries] = useState<OutboxEntry[]>([])
  const [busy, setBusy] = useState(false)
  useEffect(() => {
    if (userId === undefined) return undefined
    let live = true
    const read = () => void waiting(userId).then((found) => { if (live) setEntries(found) }, () => undefined)
    const send = () => void sendWaiting(userId).catch(() => undefined)
    read()
    send()
    window.addEventListener(OUTBOX_EVENT, read)
    window.addEventListener('online', send)
    const timer = window.setInterval(send, RETRY_MS)
    return () => {
      live = false
      window.removeEventListener(OUTBOX_EVENT, read)
      window.removeEventListener('online', send)
      window.clearInterval(timer)
    }
  }, [userId])
  const retry = async (id?: string) => {
    if (userId === undefined) return
    setBusy(true)
    try {
      await sendWaiting(userId, id)
    } finally {
      setBusy(false)
    }
  }
  return { entries, busy, retry, remove: discard }
}
