import { useSyncExternalStore } from 'react'

import { SAVED_COPY_EVENT, savedCopy } from '../api/savedCopies'

function subscribe(changed: () => void) {
  window.addEventListener(SAVED_COPY_EVENT, changed)
  return () => window.removeEventListener(SAVED_COPY_EVENT, changed)
}

/** Says when a page shows what this device saved earlier because StratAI could not be reached. It stays until the page is
 * loaded again, because what is on the page stays old until then too. */
export function SavedCopyNotice() {
  const saved = useSyncExternalStore(subscribe, savedCopy)
  if (!saved) return null
  const time = <time dateTime={saved.from}>{new Date(saved.from).toLocaleString([], { weekday: 'short', hour: 'numeric', minute: '2-digit' })}</time>
  return (
    <div className="notice notice-warn no-print" role="status">
      <p>{saved.back ? <><strong>StratAI is answering again.</strong> Parts of this page may still be from {time}.</>
        : <><strong>No connection to StratAI.</strong> This page shows what this device saved {time}. Scouting still works.</>}</p>
      <button type="button" className="secondary" onClick={() => window.location.reload()}>
        {saved.back ? 'Load the latest' : 'Try again'}</button>
    </div>
  )
}
