import type { ReactNode } from 'react'

import { dateTimeText } from '../dashboard/labels'
import { ApiRequestError } from '../api/client'
import { useAuth } from '../auth/authState'
import { useSession } from '../state/session'
import { useWriteAccess } from '../state/useWriteAccess'

export { useAction, useLoad } from './hooks'

export function ErrorNotice({ error }: { error: unknown }) {
  if (!error) return null
  if (error instanceof ApiRequestError) {
    return (
      <div className="notice notice-error" role="alert">
        {error.message}
        <details className="small muted"><summary>Technical details</summary><code>{error.code}</code> ({error.status})
          {error.requestId && <> · request {error.requestId}</>}</details>
      </div>
    )
  }
  return <div className="notice notice-error" role="alert">{String((error as Error)?.message ?? error)}</div>
}

export function SuccessNotice({ message }: { message: string | null }) {
  return message ? <div className="notice notice-ok" role="status">{message}</div> : null
}

const TONES: Record<string, string> = {
  // done / authoritative
  reviewed_approved: 'ok', approved: 'ok', established: 'ok', active: 'ok', complete: 'ok', computed: 'ok',
  categories: 'ok', recorded: 'ok', uploaded: 'ok', submitted_ok: 'ok', met: 'ok',
  // waiting on a person
  awaiting_human_review: 'wait', awaiting_review: 'wait', awaiting_sign_off: 'wait', submitted: 'wait',
  draft_complete_not_submitted: 'wait', awaiting_codings: 'wait',
  // incomplete or provisional
  structured_spec_incomplete: 'warn', draft: 'warn', incomplete: 'warn', provisional: 'warn', stale_codings: 'warn',
  // missing / not met
  missing: 'bad', no_structured_spec: 'bad', not_met: 'bad',
  // history
  superseded: 'old', archived: 'old',
}

export function StateBadge({ state, label }: { state: string; label?: string }) {
  return <span className={`badge badge-${TONES[state] ?? 'old'}`}>{label ?? state.replaceAll('_', ' ')}</span>
}

export function Sha({ value }: { value: string | null | undefined }) {
  if (!value) return <span className="muted">—</span>
  return <code title={value} className="sha">{value.slice(0, 12)}…</code>
}

export function When({ value }: { value: string | null | undefined }) {
  if (!value) return <span className="muted">—</span>
  return <time dateTime={value} title={value}>{dateTimeText(value)}</time>
}

export function Section({ title, children, actions }: { title: string; children: ReactNode; actions?: ReactNode }) {
  return (
    <section className="card">
      <header className="card-head">
        <h2>{title}</h2>
        {actions}
      </header>
      {children}
    </section>
  )
}

/** Shown in place of write controls when this browser cannot write, with the reason. */
export function WriteGate({ children }: { children: ReactNode }) {
  const { access, canWrite, actor, accountWrites } = useSession()
  const { signedIn, role } = useAuth()
  // A signed-in member who is not an administrator cannot enter the platform write token (only the administrators'
  // session bar takes it), so the check is not asked for and the reason is said plainly. The API still refuses any
  // write without the token, whatever this shows.
  const memberWithoutToken = signedIn && role !== 'admin'
  useWriteAccess(!memberWithoutToken)
  if (memberWithoutToken) {
    return <p className="notice notice-info">Only an administrator can make changes here.</p>
  }
  if (canWrite) return <>{children}</>
  let reason = 'Checking whether you can make changes…'
  if (access && !access.writes_enabled) reason = 'Saving is turned off on this server. '
    + 'This site is read-only. To add or change anything, run StratAI with HUMAN_INPUTS_WRITE_TOKEN set (see docs/DEPLOYMENT.md).'
  else if (access && !access.token_accepted) reason = accountWrites
    ? (access.auth_mode === 'session_and_token'
      ? 'Sign in as an administrator and enter the access key (top of the page) to make changes.'
      : 'Sign in as an administrator to make changes.')
    : 'Enter a valid access key (top of the page) to make changes.'
  else if (access && !actor.trim()) reason = 'Enter your name (top of the page), so StratAI can record who made the change.'
  else if (!access) reason = 'StratAI cannot be reached, so you cannot make changes right now.'
  return <p className="notice notice-info">{reason}</p>
}

export function LoadState({ loading, error }: { loading: boolean; error: unknown }) {
  if (error) return <ErrorNotice error={error} />
  return loading ? <p className="muted">Loading…</p> : null
}
