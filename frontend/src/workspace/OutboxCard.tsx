import type { OutboxEntry } from './outbox'
import type { useOutbox } from './useOutbox'

const KIND: Record<OutboxEntry['kind'], string> = { report: 'Match report', pit: 'Pit report', photo: 'Photo' }

/** What is still only on this phone, and what the server would not take. Nothing is shown when everything is sent. */
export function OutboxCard({ outbox }: { outbox: ReturnType<typeof useOutbox> }) {
  const { entries, busy, retry, remove } = outbox
  if (entries.length === 0) return null
  const refused = entries.filter((e) => e.refused)
  const unsent = entries.length - refused.length
  return (
    <section className="card" aria-labelledby="outbox-heading">
      <h2 id="outbox-heading">On this phone, not sent yet</h2>
      {unsent > 0 && <p role="status">{unsent} {unsent === 1 ? 'entry waits' : 'entries wait'} for a connection and{' '}
        {unsent === 1 ? 'sends itself' : 'send themselves'} while StratAI is open. Do not clear this browser&apos;s data before then.</p>}
      <ul className="assignment-list">
        {entries.map((e) => (
          <li key={e.id}>
            <span><strong>{KIND[e.kind]}</strong> · {e.label}{e.refused && <><br />
              <span className="small">Not accepted: {e.refused}</span></>}</span>
            {e.refused && (
              <span className="actions">
                <button type="button" className="secondary" disabled={busy} onClick={() => void retry(e.id)}>Try again</button>
                <button type="button" className="link danger" onClick={() => {
                  if (window.confirm(`Delete this ${KIND[e.kind].toLowerCase()} for good?`)) void remove(e.id)
                }}>Delete</button>
              </span>
            )}
          </li>
        ))}
      </ul>
      {unsent > 0 && <button type="button" className="secondary" disabled={busy} onClick={() => void retry()}>
        {busy ? 'Sending…' : 'Send now'}</button>}
    </section>
  )
}
