// Coach writes (P8-M4 (d), P8-Q8): store a coach strategy or a coach observation.
// - Hosted, the signed-in account authorizes the write and its name is recorded (administrators and the strategy team).
//   Where a write token is used instead, the token and the name come from the session (memory only; the name is a label).
// - Writes are gated (WriteGate). While one is in flight the button is aria-disabled (it keeps focus) and a
//   synchronous guard ignores further clicks, so a double click cannot submit twice.
// - The outcome is announced through a status region that is always rendered (a region inserted together with its
//   message is often not read).
// - Nothing is retried automatically. The server's stored result, or its refusal, is shown as returned.

import { useRef, useState, type FormEvent, type ReactNode } from 'react'

import { ApiRequestError } from '../api/client'
import { dashboardApi } from '../api/dashboard'
import type { CoachObservationStored, CoachStrategyStored, Strategy } from '../api/generated'
import { useAuth } from '../auth/authState'
import { WriteGate } from '../components/common'
import { useSession } from '../state/session'
import { RefusalNotice, When } from './display'
import { StrategyTable } from './strategy'
import { localInputToIso } from './asOfParams'

/** A write whose fate is unknown (the connection failed after sending) must not be repeated blindly. */
function WriteError({ error, what }: { error: unknown; what: string }) {
  // network_error/timeout: the fate is unknown. malformed_response is a 2xx: the write was accepted.
  const unknownOutcome = error instanceof ApiRequestError && (error.code === 'network_error' || error.code === 'timeout'
    || error.code === 'malformed_response')
  const accepted = error instanceof ApiRequestError && error.code === 'malformed_response'
  return (
    <>
      <RefusalNotice error={error} what={what} />
      {unknownOutcome && <p className="notice notice-warn">{accepted
        ? 'It was saved, but StratAI could not read the reply.'
        : 'The connection dropped, so it may or may not have been saved.'} Reload the page and check before
        saving again, or it could be saved twice.</p>}
    </>
  )
}

/** The name a coach write is recorded under: the account's when the account authorizes it, else the one typed. */
function useCoachName(): string {
  const { session } = useAuth()
  const { actor } = useSession()
  return (session.account_writes && session.user?.name) || actor.trim()
}

/** Shows the save button to whoever the API will accept it from: a signed-in member with the strategy tools where the
 * account authorizes writes, otherwise whoever holds the write token (WriteGate). */
function CoachWriteGate({ children }: { children: ReactNode }) {
  const { signedIn, session, can } = useAuth()
  if (!signedIn || !session.account_writes) return <WriteGate>{children}</WriteGate>
  if (can('strategy_tools')) return <>{children}</>
  return <p className="notice notice-info">Only administrators and the strategy team can save this.</p>
}

function useWrite<T>() {
  const [state, setState] = useState<{ busy: boolean; result: T | null; error: unknown }>({ busy: false, result: null, error: null })
  const inFlight = useRef(false) // synchronous: a second click in the same frame cannot submit twice
  const submit = async (write: () => Promise<T>) => {
    if (inFlight.current) return
    inFlight.current = true
    setState({ busy: true, result: null, error: null })
    try {
      setState({ busy: false, result: await write(), error: null })
    } catch (error) {
      setState({ busy: false, result: null, error })
    } finally {
      inFlight.current = false
    }
  }
  return { ...state, submit }
}

/**
 * Stays mounted while the coach edits (a remount would lose a write still in flight and its outcome). The outcome
 * always describes the strategy that was sent; when the editor has changed since, that is said explicitly.
 */
export function SaveCoachStrategy({ eventKey, matchKey, strategy, valid = true }: { eventKey: string; matchKey: string;
  strategy: Strategy; valid?: boolean }) {
  const name = useCoachName()
  const write = useWrite<CoachStrategyStored>()
  const [sent, setSent] = useState<string | null>(null)
  const current = JSON.stringify(strategy)
  const save = () => {
    if (!valid || write.busy) return // a click while in flight must not overwrite what was sent
    setSent(current)
    void write.submit(() => dashboardApi.coachStrategy({ event_key: eventKey, match_key: matchKey, author: name,
      strategy }))
  }
  const edited = sent !== null && sent !== current
  return (
    <div className="coach-write">
      <h3>Save your plan</h3>
      <StrategyTable strategy={strategy} caption="Plan to save" />
      <CoachWriteGate>
        <button type="button" disabled={!valid && !write.busy} aria-disabled={write.busy || undefined} onClick={save}>
          {write.busy ? 'Saving…' : 'Save this plan'}
        </button>
      </CoachWriteGate>
      {!valid && <p className="small muted">Fix the plan above before saving it.</p>}
      <div role="status" className="live-status">
      {write.error != null && <WriteError error={write.error} what="Saving the plan" />}
      {write.result && (
        <p className="notice notice-ok">Saved by {write.result.author}, <When value={write.result.created_at} />.</p>
      )}
      {(write.busy || write.result || write.error != null) && edited && (
        <p className="notice notice-info">This is about the plan as it was when you pressed Save. Your changes
          since then are not saved.</p>
      )}
      </div>
    </div>
  )
}

export function RecordObservation({ eventKey, teams }: { eventKey: string; teams: number[] }) {
  const name = useCoachName()
  const write = useWrite<CoachObservationStored>()
  const [team, setTeam] = useState(teams[0] ?? 0)
  const [kind, setKind] = useState<'robot_unavailable' | 'component_unavailable'>('robot_unavailable')
  const [component, setComponent] = useState<'auto' | 'teleop' | 'endgame'>('auto')
  const [observedAt, setObservedAt] = useState('')
  const observedIso = localInputToIso(observedAt)
  const submit = (event: FormEvent) => {
    event.preventDefault()
    if (!observedIso) return
    void write.submit(() => dashboardApi.coachObservation({ event_key: eventKey, team_number: team, kind,
      ...(kind === 'component_unavailable' ? { component } : {}), observed_at: observedIso, observer: name }))
  }
  return (
    <form className="coach-write" onSubmit={submit} aria-labelledby="observation-heading">
      <h3 id="observation-heading">Report a robot problem</h3>
      <p className="small muted">StratAI takes this into account for matches after the time you saw it and saved it.
        It never changes earlier matches.</p>
      <div className="form-row">
        <label>Team
          <select value={team} onChange={(e) => setTeam(Number(e.target.value))}>
            {teams.map((t) => <option key={t} value={t}>{t}</option>)}
          </select>
        </label>
        <label>Problem
          <select value={kind} onChange={(e) => setKind(e.target.value as typeof kind)}>
            <option value="robot_unavailable">The robot cannot play</option>
            <option value="component_unavailable">It cannot score in one part of the match</option>
          </select>
        </label>
        {kind === 'component_unavailable' && (
          <label>Part of the match
            <select value={component} onChange={(e) => setComponent(e.target.value as typeof component)}>
              <option value="auto">auto</option><option value="teleop">teleop</option><option value="endgame">endgame</option>
            </select>
          </label>
        )}
        <label>When you saw it
          <input type="datetime-local" value={observedAt} onChange={(e) => setObservedAt(e.target.value)} required />
        </label>
      </div>
      <CoachWriteGate>
        <button type="submit" disabled={!observedIso} aria-disabled={write.busy || undefined}>{write.busy ? 'Saving…' : 'Save the problem'}</button>
      </CoachWriteGate>
      <div role="status" className="live-status">
      {write.error != null && <WriteError error={write.error} what="Saving the problem" />}
      {write.result && (
        <p className="notice notice-ok">Saved: team {write.result.observation.team_number},{' '}
          {write.result.observation.component ? `cannot score in ${write.result.observation.component}` : 'cannot play'},
          seen <When value={write.result.observation.observed_at} /> by {write.result.observation.observer}.</p>
      )}
      </div>
    </form>
  )
}
