// What the drive team and scouting pages share: the event they work on and its matches.

import { useState } from 'react'

import { dashboardApi } from '../api/dashboard'
import type { ScheduledMatchOut } from '../api/generated'
import { useLoad } from '../components/hooks'
import { useTeamEvents } from '../team/teamEvents'

/** The event a dashboard works on: the one chosen on the page, else the team's current event (Team > Settings > Our
 * events: pinned, happening now, next or most recent). Every member can read it, not only administrators. */
export function useEventKey(first: string | null = null): [string, (key: string) => void, boolean, ReturnType<typeof useTeamEvents>] {
  const events = useTeamEvents()
  const [chosen, setChosen] = useState<string | null>(first)
  return [chosen ?? events.current_event_key ?? '', setChosen, events.loading, events]
}

export function useMatches(eventKey: string) {
  return useLoad(async () => (eventKey ? (await dashboardApi.eventMatches(eventKey, null)).matches : []), [eventKey])
}

export function teamsOf(match: ScheduledMatchOut | undefined): { team: number; color: 'red' | 'blue' }[] {
  if (!match) return []
  return [...match.red_team_numbers.map((team) => ({ team, color: 'red' as const })),
    ...match.blue_team_numbers.map((team) => ({ team, color: 'blue' as const }))]
}

export function matchLabel(match: { competition_level: string | null; set_number: number | null; match_number: number | null;
  match_key: string }): string {
  if (match.competition_level === 'qualification' && match.match_number) return `Qualification ${match.match_number}`
  return match.match_key.split('_').pop() ?? match.match_key
}

/** "in 12 min", "in 1 h 5 min", "6 min ago". */
export function untilText(ms: number): string {
  const minutes = Math.round(Math.abs(ms) / 60_000)
  if (minutes === 0) return 'now'
  const days = Math.floor(minutes / 1440)
  const text = days > 0 ? `${days} day${days === 1 ? '' : 's'}`
    : minutes >= 60 ? `${Math.floor(minutes / 60)} h${minutes % 60 ? ` ${minutes % 60} min` : ''}` : `${minutes} min`
  return ms >= 0 ? `in ${text}` : `${text} ago`
}
