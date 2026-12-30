// What the team itself recorded about a robot (2026-12-29): ratings, answers, notes, the pit report and photos. Shown to
// administrators, the strategy team and the drive team (scouting_view), on match pages, team pages and the live draft
// board. Private to the team; the shared defense and feeding numbers elsewhere are separate.

import { useState } from 'react'
import { Link } from 'react-router-dom'

import { teamScouting, type ScoutingReport, type TeamNotes } from '../auth/api'
import { useAuth } from '../auth/authState'
import { ErrorNotice, useAction, useLoad, When } from '../components/common'
import { matchNameFromKey, teamPath } from '../dashboard/routing'
import { EventName } from './EventChooser'
import { PartUnavailable } from './EventParts'
import { AnswerList, AnswerSummaries } from './Questions'
import { Rating } from './Rating'

const FIRST_NOTES = 3

function useNotes(eventKey: string, teams: number[]) {
  const { can } = useAuth()
  const allowed = can('scouting_view') && teams.length > 0
  const notes = useLoad(async () => (allowed ? (await teamScouting.teams(eventKey, teams)).teams : null),
    [eventKey, teams.join(','), allowed])
  return { allowed, ...notes }
}

const recorded = (t: TeamNotes) => t.reports > 0 || t.pit !== null || t.photos.length > 0

/** One team, in full: the team page and the draft board's drawer. */
export function TeamNotebook({ eventKey, team, level = 2 }: { eventKey: string; team: number; level?: 2 | 3 }) {
  const { allowed, data, error, loading, reload } = useNotes(eventKey, [team])
  if (!allowed) return null
  const Heading = `h${level}` as const
  const notes = data?.[0]
  return (
    <section className={level === 2 ? 'card' : undefined} aria-labelledby={`notebook-${team}`}>
      <Heading id={`notebook-${team}`}>Our scouting of team {team}</Heading>
      {error != null && <PartUnavailable what="your team's scouting" error={error} retry={reload} />}
      {loading && !data && <p className="loading" role="status">Loading your team&apos;s scouting…</p>}
      {notes && <Notes notes={notes} eventKey={eventKey} reload={reload} />}
    </section>
  )
}

/** Both alliances of a match, one line each, opening to everything recorded. */
export function MatchNotebook({ eventKey, red, blue }: { eventKey: string; red: number[]; blue: number[] }) {
  const { allowed, data, error, loading, reload } = useNotes(eventKey, [...red, ...blue])
  if (!allowed) return null
  return (
    <section className="card" aria-labelledby="notebook-heading">
      <h2 id="notebook-heading">What our scouts saw</h2>
      {data && data.some(recorded) && <p className="small muted">Tap a team for its notes, answers and photos. Private to your team.</p>}
      {error != null && <PartUnavailable what="your team's scouting" error={error} retry={reload} />}
      {loading && !data && <p className="loading" role="status">Loading your team&apos;s scouting…</p>}
      {data && !data.some(recorded) && <p className="muted">Nobody has scouted these teams yet.</p>}
      {data && data.some(recorded) && data.map((t) => (
        <details key={t.team_number} className="notebook-team">
          <summary><strong className={red.includes(t.team_number) ? 'alliance-red' : 'alliance-blue'}>{t.team_number}</strong>{' '}
            {recorded(t) ? <span className="small">defense <Rating of={t.profile} what="defense" /> · feeding{' '}
              <Rating of={t.profile} what="feeding" />{t.pit && ' · pit visited'}</span> : <span className="small muted">not scouted</span>}
          </summary>
          <Notes notes={t} eventKey={eventKey} reload={reload} />
          <p className="small"><Link to={teamPath(eventKey, t.team_number)}>Team {t.team_number}&apos;s page</Link></p>
        </details>
      ))}
    </section>
  )
}

function Notes({ notes, eventKey, reload }: { notes: TeamNotes; eventKey: string; reload: () => Promise<void> }) {
  if (!recorded(notes)) return <p className="muted">Your scouts have not recorded anything about this team here yet.</p>
  return (
    <>
      {notes.reports > 0 && (
        <>
          <dl className="facts">
            <dt>Defense (0–5)</dt><dd><Rating of={notes.profile} what="defense" /></dd>
            <dt>Feeding (0–5)</dt><dd><Rating of={notes.profile} what="feeding" /></dd>
            <dt>Reports</dt><dd>{notes.reports} from {notes.scouts} scout{notes.scouts === 1 ? '' : 's'}</dd>
          </dl>
          <AnswerSummaries answers={notes.answers} />
          <Reports reports={notes.notes} />
        </>
      )}
      {notes.pit && (
        <div className="pit-visit">
          <h3>Pit visit{notes.pit.event_key !== eventKey && <> at <EventName eventKey={notes.pit.event_key} /></>}</h3>
          <AnswerList answers={notes.pit.answers} />
          {notes.pit.notes && <p className="user-text">{notes.pit.notes}</p>}
          <p className="small muted">{notes.pit.scout}, <When value={notes.pit.submitted_at} /></p>
        </div>
      )}
      <Photos notes={notes} reload={reload} />
    </>
  )
}

function Reports({ reports }: { reports: ScoutingReport[] }) {
  const [all, setAll] = useState(false)
  const said = reports.filter((r) => r.notes || r.answers.some((a) => a.type === 'text'))
  if (said.length === 0) return null
  return (
    <>
      <h3>What scouts wrote</h3>
      <ul className="scout-notes">
        {(all ? said : said.slice(0, FIRST_NOTES)).map((r) => (
          <li key={r.report_id}>
            {r.notes && <span className="user-text">{r.notes}</span>}
            <AnswerList answers={r.answers.filter((a) => a.type === 'text')} />
            <span className="small muted">{matchNameFromKey(r.match_key)} · {r.scout}</span>
          </li>
        ))}
      </ul>
      {!all && said.length > FIRST_NOTES && <button type="button" className="link" onClick={() => setAll(true)}>
        Show all {said.length}</button>}
    </>
  )
}

function Photos({ notes, reload }: { notes: TeamNotes; reload: () => Promise<void> }) {
  const action = useAction()
  if (notes.photos.length === 0) return null
  return (
    <>
      <ul className="robot-photos">
        {notes.photos.map((p, i) => (
          <li key={p.photo_id}>
            <a href={teamScouting.photoUrl(p.photo_id)} target="_blank" rel="noopener">
              <img src={teamScouting.photoUrl(p.photo_id)} loading="lazy" alt={`Team ${notes.team_number}'s robot, photo ${i + 1}`} /></a>
            {p.can_delete && <button type="button" className="link danger" disabled={action.busy} aria-label={`Delete photo ${i + 1}`}
              onClick={() => {
                if (!window.confirm('Delete this photo for good?')) return
                void action.run(() => teamScouting.deletePhoto(p.photo_id)).then((ok) => { if (ok) void reload() })
              }}>Delete</button>}
          </li>
        ))}
      </ul>
      <ErrorNotice error={action.error} />
    </>
  )
}
