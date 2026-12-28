import { useCallback, useEffect, useMemo, useState, type ReactNode } from 'react'

import { ApiRequestError } from '../api/http'
import { clearScoutDrafts } from '../workspace/scoutDraft'
import { auth, type SessionInfo } from './api'
import { AuthContext, makeAuth, SIGNED_OUT } from './authState'

/** While the sign-in check cannot be made, it is tried again this often. */
const RETRY_MS = 10_000

/** A 404 for GET /auth/session means the API answering has no team-account routes: it runs older code. */
function isOutdatedApi(caught: unknown): boolean {
  return caught instanceof ApiRequestError && caught.status === 404
}

/** The session, or an error if the reply does not say whether anyone is signed in (e.g. an empty object). */
async function readSession(): Promise<SessionInfo> {
  const found = await auth.session()
  if (typeof found?.authenticated !== 'boolean') {
    throw new ApiRequestError('malformed_response', 'The sign-in check gave an unexpected answer.', 200, null)
  }
  return found
}

/** Provides the signed-in member (authState.ts) to the whole app.
 *
 * "Signed out" is only ever what the server said. A check that could not be made (dropped Wi-Fi, a server error) says
 * nothing about who is signed in: a session already known is kept, and before one is known the app says it cannot
 * reach StratAI and keeps trying, instead of sending a signed-in person to the login page. */
export function AuthProvider({ children }: { children: ReactNode }) {
  const [session, setSession] = useState<SessionInfo>(SIGNED_OUT)
  const [state, setState] = useState<'loading' | 'ready' | 'unreachable' | 'outdated'>('loading')

  const accept = useCallback((found: SessionInfo) => { setSession(found); setState('ready') }, [])
  const fail = useCallback((caught: unknown) => {
    if (isOutdatedApi(caught)) {
      setSession(SIGNED_OUT)
      setState('outdated')
    } else setState((was) => (was === 'loading' ? 'unreachable' : was))
  }, [])
  const refresh = useCallback(() => readSession().then(accept, fail), [accept, fail])

  /** Rejects when the server could not be asked: the member is then still signed in, and the caller says so. */
  const signOut = useCallback(async () => {
    await auth.logout()
    clearScoutDrafts()
    setSession((was) => ({ ...SIGNED_OUT, access_policy: was.access_policy, signup_open: was.signup_open }))
    await refresh()
  }, [refresh])

  // The first load: state is set only in the promise's callbacks, and not after unmounting.
  useEffect(() => {
    let live = true
    readSession().then((found) => { if (live) accept(found) }, (caught: unknown) => { if (live) fail(caught) })
    return () => { live = false }
  }, [accept, fail])

  useEffect(() => {
    if (state !== 'unreachable') return undefined
    const timer = window.setInterval(() => void refresh(), RETRY_MS)
    return () => window.clearInterval(timer)
  }, [state, refresh])

  const value = useMemo(() => makeAuth(state === 'ready' || state === 'outdated', session, accept, refresh, signOut,
    state === 'outdated', state === 'unreachable'), [state, session, accept, refresh, signOut])
  return <AuthContext.Provider value={value}>{children}</AuthContext.Provider>
}
