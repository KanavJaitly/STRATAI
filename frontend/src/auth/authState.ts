import { createContext, useContext } from 'react'

import type { Role, SessionInfo } from './api'

// Who is signed in, and what their role may do. AuthProvider (AuthContext.tsx) loads it from GET /auth/session when the
// app starts and replaces it with the answer of every sign-up, sign-in, sign-out and password reset.
//
// This decides what the interface shows. It is never what protects anything: every permission is checked again by
// the API on every request (api/session.py, workspaces/), so hiding a link is a convenience, not a control.

export const SIGNED_OUT: SessionInfo = { authenticated: false, access_policy: 'open', email_delivery_configured: false }

/** Why team accounts cannot work against this server, if they cannot:
 * - api_outdated: the API answered GET /auth/session with 404, so it is running code from before team accounts;
 * - schema_missing: the API has the routes, but its database lacks migration 0012. */
export type AccountsUnavailable = 'api_outdated' | 'schema_missing' | null

export interface Auth {
  /** False until the first GET /auth/session has answered. */
  ready: boolean
  /** True when no GET /auth/session has succeeded yet and the last one could not be made or answered. */
  unreachable: boolean
  accountsUnavailable: AccountsUnavailable
  session: SessionInfo
  signedIn: boolean
  role: Role | null
  can: (permission: string) => boolean
  /** Replace the session with an answer the API just gave (sign-up, sign-in, password reset). */
  setSession: (session: SessionInfo) => void
  refresh: () => Promise<void>
  signOut: () => Promise<void>
}

export const AuthContext = createContext<Auth | null>(null)

export function makeAuth(ready: boolean, session: SessionInfo, setSession: (s: SessionInfo) => void,
  refresh: () => Promise<void>, signOut: () => Promise<void>, apiOutdated = false, unreachable = false): Auth {
  const permissions = new Set(session.permissions ?? [])
  return {
    ready, unreachable, session, setSession, refresh, signOut,
    accountsUnavailable: apiOutdated ? 'api_outdated' : session.accounts_available === false ? 'schema_missing' : null,
    signedIn: session.authenticated,
    role: session.authenticated ? session.role ?? null : null,
    can: (permission) => session.authenticated && permissions.has(permission),
  }
}

// Without a provider (a page rendered on its own in a test), the app behaves as it always has: nobody is signed in
// and the public routes are open.
const FALLBACK = makeAuth(true, SIGNED_OUT, () => {}, async () => {}, async () => {})

export function useAuth(): Auth {
  return useContext(AuthContext) ?? FALLBACK
}
