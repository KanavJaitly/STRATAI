import type { ReactNode } from 'react'

import { formatValue } from '../lib/format'

const STATUS_TONE: Record<string, string> = {
  validated: 'ok', validated_as_measured: 'ok', moderate_held_out: 'wait', descriptive: 'old',
  not_validated: 'warn', descriptive_definition_pending: 'warn', insufficient_data: 'bad',
  machine_extracted_unverified: 'warn',
}

/** A result's own validation status, shown as it was returned. */
export function ValidationBadge({ status }: { status: unknown }) {
  if (typeof status !== 'string' || !status) return null
  return <span className={`badge badge-${STATUS_TONE[status] ?? 'old'}`} title="validation status">{status.replaceAll('_', ' ')}</span>
}

/** A table of flat records; nested values are summarized, never hidden silently. */
export function DataTable<T extends Record<string, unknown>>({ rows, columns, caption, empty = 'No rows.',
  render }: { rows: T[]; columns: (keyof T & string)[]; caption?: string; empty?: string;
  render?: Partial<Record<keyof T & string, (row: T) => ReactNode>> }) {
  if (!rows.length) return <p className="muted">{empty}</p>
  return (
    <div className="table-scroll" tabIndex={0} role="group" aria-label={caption ?? 'Table'}>
      <table className="grid compact">
        {caption && <caption>{caption}</caption>}
        <thead><tr>{columns.map((c) => <th key={c}>{c.replaceAll('_', ' ')}</th>)}</tr></thead>
        <tbody>
          {rows.map((row, i) => (
            <tr key={i}>{columns.map((c) => <td key={c}>{render?.[c] ? render[c]!(row) : formatValue(row[c])}</td>)}</tr>
          ))}
        </tbody>
      </table>
    </div>
  )
}

/** The full response, for anyone who needs to check what the API returned. */
export function RawJson({ value, label = 'Full response' }: { value: unknown; label?: string }) {
  return (
    <details className="raw">
      <summary>{label}</summary>
      <pre>{JSON.stringify(value, null, 2)}</pre>
    </details>
  )
}
