// How old an event's results are, and a nudge when they change. While the page is visible it asks the API once a minute
// (a cheap read); when a stored match has changed it calls onChanged, so an open page updates without a refresh.

import { useEffect, useEffectEvent, useState } from 'react'

import { dashboardApi } from '../api/dashboard'
import type { EventDataStatusResponse } from '../api/generated'
import { ageText } from '../lib/format'

const CHECK_EVERY_MS = 60_000
/** During an event, results older than this are called out. */
const STALE_AFTER_MS = 15 * 60_000

export function DataFreshness({ eventKey, onChanged }: { eventKey: string; onChanged?: () => void }) {
  const [seen, setSeen] = useState<{ eventKey: string; status: EventDataStatusResponse; now: number; lost: boolean } | null>(null)
  const changed = useEffectEvent(() => onChanged?.())

  useEffect(() => {
    if (!eventKey) return undefined
    const controller = new AbortController()
    let live = true
    let last: string | null | undefined
    const check = async () => {
      if (document.visibilityState === 'hidden') return
      try {
        const status = await dashboardApi.eventDataStatus(eventKey, controller.signal)
        if (!live) return
        setSeen({ eventKey, status, now: Date.now(), lost: false })
        if (last !== undefined && last !== status.last_changed_at) changed()
        last = status.last_changed_at
      } catch {
        if (live) setSeen((was) => (was?.eventKey === eventKey ? { ...was, now: Date.now(), lost: true } : null))
      }
    }
    void check()
    const timer = window.setInterval(() => void check(), CHECK_EVERY_MS)
    const onVisible = () => { if (document.visibilityState === 'visible') void check() } // back from another app
    document.addEventListener('visibilitychange', onVisible)
    return () => {
      live = false
      controller.abort()
      window.clearInterval(timer)
      document.removeEventListener('visibilitychange', onVisible)
    }
  }, [eventKey])

  if (!seen || seen.eventKey !== eventKey) return null // nothing known yet (or the check is refused): say nothing
  const { status, now, lost } = seen
  const updated = status.last_checked_at ?? status.last_changed_at
  const age = updated ? now - Date.parse(updated) : null
  const exact = updated ? new Date(updated).toLocaleString() : undefined
  if (lost) {
    return <p className="notice notice-warn freshness" role="status">StratAI cannot be reached, so new results will not
      appear yet.{age !== null && <> Results here were last updated <time dateTime={updated!} title={exact}>{ageText(age)}</time>.</>}</p>
  }
  if (status.in_progress && age === null) {
    return <p className="notice notice-warn freshness" role="status">This event is under way, but StratAI has no results for
      it yet.</p>
  }
  if (age === null) return null
  if (status.in_progress && age > STALE_AFTER_MS) {
    return <p className="notice notice-warn freshness" role="status">Results were last updated{' '}
      <time dateTime={updated!} title={exact}>{ageText(age)}</time>. This event is under way, so scores and predictions
      here may be out of date.</p>
  }
  return <p className="small muted freshness">Results last updated <time dateTime={updated!} title={exact}>{ageText(age)}</time>.</p>
}
