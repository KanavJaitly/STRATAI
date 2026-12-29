import { ApiRequestError } from '../api/client'
import { refusalInfo } from '../dashboard/refusals'
import { OurEventsSwitch } from '../team/OurEventsSwitch'
import type { useTeamEvents } from '../team/teamEvents'
import { EventChooser } from './EventChooser'
import { seasonOf } from './events'

/** Our events as one-tap buttons; any other event behind "Another event" (folded when the team has listed events).
 * Keyed by the event's year, so the chooser opens on the right year when the event changes from outside. */
export function EventSection({ eventKey, onChange, events }: { eventKey: string; onChange: (key: string) => void;
  events: ReturnType<typeof useTeamEvents> }) {
  if (events.error) {
    return (
      <section className="card">
        <PartUnavailable what="your team's events" error={events.error} retry={events.reload} />
        <EventChooser value={eventKey} onChange={onChange} />
      </section>
    )
  }
  const chooser = <EventChooser key={seasonOf(eventKey) ?? 'none'} value={eventKey} onChange={onChange} />
  if (events.team_events.length === 0) {
    return (
      <section className="card">
        {chooser}
        <p className="muted small">An administrator can list the team&apos;s events in Team &gt; Settings.</p>
      </section>
    )
  }
  return (
    <section className="card event-switch">
      <OurEventsSwitch events={events} value={eventKey} onChange={onChange} />
      <details className="event-fold-inline">
        <summary>Another event</summary>
        {chooser}
      </details>
    </section>
  )
}

/** One part of a dashboard that could not be loaded: what is missing, why, and a way to try again. A part never just
 * disappears, because a missing plan then looks the same as no plan. */
export function PartUnavailable({ what, error, retry }: { what: string; error: unknown; retry: () => Promise<void> }) {
  const code = error instanceof ApiRequestError ? error.code : ''
  const info = refusalInfo(code, error instanceof Error ? error.message : String(error))
  return (
    <div className="notice notice-warn" role="alert">
      <p><strong>Could not load {what}.</strong> {info.explanation}</p>
      <button type="button" className="secondary" onClick={() => void retry()}>Try again</button>
    </div>
  )
}
