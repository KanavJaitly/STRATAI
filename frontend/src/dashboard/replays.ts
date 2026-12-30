import { matchReplays } from '../auth/api'
import { useAuth } from '../auth/authState'
import { useResource } from '../components/useResource'

/** The event's matches with a replay page. An extra from outside: when it cannot be read, no link is shown. */
export function useReplays(eventKey: string, wanted = true): Set<string> {
  const { signedIn } = useAuth()
  const { data } = useResource(() => matchReplays(eventKey), `replays:${eventKey}`, wanted && signedIn)
  return new Set(data?.match_keys)
}
