import type { ReactNode } from 'react'
import { Link, useLocation, useParams, useSearchParams } from 'react-router-dom'

import { explorer } from '../../api/client'
import { dashboardApi } from '../../api/dashboard'
import type { EventMatchesResponse, ScoutingView, TeamStrengthView } from '../../api/generated'
import { eventStandings, type Standing } from '../../auth/api'
import { useAuth } from '../../auth/authState'
import { PageLink } from '../../auth/guards'
import { DataFreshness } from '../../components/DataFreshness'
import { useResource } from '../../components/useResource'
import { useOurTeam } from '../../team/ours'
import { SkillsGraph } from '../../workspace/SkillsGraph'
import { TeamNotebook } from '../../workspace/TeamNotebook'
import { AsOfControl } from '../asOf'
import { MatchVideo } from '../MatchVideo'
import { BarChart } from '../charts'
import { teamResults } from '../teamResults'
import { TeamSeasonView } from '../TeamSeason'
import { AllianceTeams, PageHeader } from '../common'
import { MeasureValue, ResourceView, When } from '../display'
import { useAsOf } from '../asOfParams'
import { ResultCell } from '../common'
import { formatNumber, reasonText } from '../labels'
import { EventName } from '../../workspace/EventChooser'
import { useEventName } from '../../workspace/events'
import { FROM_LIVE_DRAFT, liveDraftPath, matchLabel, matchPath, seasonOf } from '../routing'

export function TeamPage() {
  const params = useParams()
  const eventKey = params.eventKey ?? ''
  const team = Number(params.team)
  const [asOf] = useAsOf()
  const valid = Number.isInteger(team) && team > 0
  const strength = useResource((s) => dashboardApi.teamStrength(team, eventKey, asOf, s), `strength:${team}:${eventKey}:${asOf}`, valid)
  const matches = useResource((s) => dashboardApi.eventMatches(eventKey, asOf, s), `matches:${eventKey}:${asOf}`, valid)
  const season = seasonOf(eventKey)
  // Where the team stands now, so not shown for a past moment.
  const teamSeason = useResource(() => explorer.teamSeason(team, season ?? 0), `season:${team}:${season}`, valid && season !== null && !asOf)
  const { signedIn } = useAuth()
  // The official standings are the current ones, so they are not shown for a past moment.
  const standings = useResource(() => eventStandings(eventKey), `standings:${eventKey}`, valid && signedIn && !asOf)
  const standing = standings.data?.teams.find((s) => s.team_number === team)
  const ours = useOurTeam()
  const eventName = useEventName(valid ? eventKey : '')
  const name = teamSeason.data?.team.name
  const back = <BackToLiveDraft />

  if (!valid) return <>{back}<PageHeader title="Team not found" subtitle={`“${params.team}” is not a team number.`} /></>
  return (
    <>
      {back}
      <PageHeader title={`Team ${team}`}
        crumbs={[{ to: season ? `/?season=${season}` : '/', label: season ? `${season} events` : 'Events' },
          { to: `/events/${encodeURIComponent(eventKey)}`, label: eventName }]}
        subtitle={<>{team === ours && <span className="ours-tag">Our team</span>}{name && `${name} · `}{eventName}</>} />
      <DataFreshness eventKey={eventKey} onChanged={() => {
        if (!asOf) { strength.refresh(); standings.refresh(); matches.refresh(); teamSeason.refresh() }
      }} />
      {(matches.data || standing) && <AtAGlance matches={matches.data} team={team} standing={standing ?? null} teams={standings.data?.teams.length ?? 0} />}
      <ResourceView resource={strength} what="Team strength">
        {(data) => <StrengthView view={data.strength} />}
      </ResourceView>
      <SkillsGraph key={`${eventKey}:${team}`} eventKey={eventKey} team={team} asOf={asOf} />
      {!asOf && <TeamNotebook eventKey={eventKey} team={team} />}
      {!asOf && <MatchVideo eventKey={eventKey} team={team} />}
      <ResourceView resource={matches} what="Match history">
        {(data) => <HistoryView data={data} team={team} />}
      </ResourceView>
      {!asOf && season !== null && (
        <ResourceView resource={teamSeason} what="Events this season">
          {(data) => <TeamSeasonView data={data} eventKey={eventKey} auto={strength.data?.strength.auto_points.season_by_event} />}
        </ResourceView>
      )}
      <AsOfControl defaultNote="Leave empty to see everything up to now." />
    </>
  )
}

/** Reached from the live draft page (?from=live-draft&event=…): the way back, top left. The router state the live page
 * attached (its selected tile and scroll position) is handed back, so this link and the browser's back button restore
 * the same board. */
function BackToLiveDraft() {
  const [search] = useSearchParams()
  const location = useLocation()
  const event = search.get('event')
  if (search.get('from') !== FROM_LIVE_DRAFT || !event) return null
  return (
    <p className="back-link">
      <Link to={liveDraftPath(event)} state={location.state as unknown}>← Back to live alliance selection</Link>
    </p>
  )
}

/** The two things people ask first: how the team is doing here, and where it is ranked. */
function AtAGlance({ matches, team, standing, teams }: { matches: EventMatchesResponse | null; team: number; standing: Standing | null; teams: number }) {
  const results = matches && teamResults(matches, team)
  const next = results?.mine.find((m) => !m.result)
  return (
    <div className="tiles">
      {results && <Tile label="Record here" value={results.played.length ? `${results.wins}-${results.losses}-${results.ties}` : '—'}
        note={results.played.length ? `won-lost-tied in ${results.played.length} match${results.played.length === 1 ? '' : 'es'}, playoffs included` : 'no match played yet'} />}
      {standing && <Tile label="Official rank" value={`${standing.rank}`} note={`of ${teams} teams${standing.ranking_score === null ? ''
        : `, ranking score ${formatNumber(standing.ranking_score, 2)}`}`} />}
      {next && <Tile label="Next match" value={<PageLink to={matchPath(next.match_key)}>{matchLabel(next)}</PageLink>} note={<When value={next.scheduled_time} />} />}
    </div>
  )
}

function Tile({ label, value, note }: { label: string; value: ReactNode; note?: ReactNode }) {
  return <div className="tile"><span className="tile-label">{label}</span><strong className="tile-value">{value}</strong>
    {note && <span className="small muted">{note}</span>}</div>
}

function ScoutingLine({ label, view }: { label: string; view: ScoutingView }) {
  return <><dt>{label} (0–5)</dt><dd><MeasureValue measure={view.score} digits={1} of="report" />
    {view.score.value !== null && view.agreement.value !== null && <span className="muted small"> · ratings agree {Math.round(view.agreement.value * 100)}%</span>}</dd></>
}

/** The P5-M3 strength view of one team at one moment (also used by the pre-match report). */
export function StrengthView({ view, compact = false, level = 2 }: { view: TeamStrengthView; compact?: boolean;
  /** The heading level of the view's title (the report nests it under an h2). */
  level?: 2 | 3 }) {
  const epa = view.epa
  const s = view.scoring
  const Title = `h${level}` as 'h2' | 'h3'
  const noEpa = epa.withheld_reason ?? (epa.total.value === null ? epa.total.absent_reason : null)
  const oldGame = !!epa.source_event_key && epa.source_event_key.slice(0, 4) < view.event_key.slice(0, 4)
  // Imported scouting only: what our own scouts wrote is in "Our scouting". Nothing imported means nothing to show.
  const imported = view.defense.score.value !== null || view.feeding.score.value !== null
  return (
    <section className={compact ? 'strength' : 'card'} aria-labelledby={`strength-${view.team_number}`}>
      <Title id={`strength-${view.team_number}`}>{compact ? `Team ${view.team_number}` : 'How it plays'}</Title>
      <div className="tiles">
        <Tile label="Average score" value={<MeasureValue measure={s.average_score} digits={0} bare hideReason />}
          note={s.average_score.value === null ? reasonText(s.average_score.absent_reason ?? 'insufficient_data') : `its alliance's score, over ${s.average_score.n} match${s.average_score.n === 1 ? '' : 'es'}`} />
        <Tile label="EPA" value={<MeasureValue measure={epa.total} digits={1} bare hideReason />}
          note={noEpa ? reasonText(noEpa) : <>points it adds{epa.source_event_key && <>, from <EventName eventKey={epa.source_event_key} /></>}{oldGame && ', an earlier game'}</>} />
        <Tile label="Consistency" value={<MeasureValue measure={s.consistency_rating} digits={0} bare hideReason />} note="0 to 100: higher means steadier scores" />
      </div>
      <dl className="facts">
        {!noEpa && <><dt>EPA by part</dt><dd>auto <MeasureValue measure={epa.auto} bare hideReason /> · teleop <MeasureValue measure={epa.teleop} bare hideReason /> · endgame{' '}
          <MeasureValue measure={epa.endgame} bare hideReason /></dd></>}
        {s.good_day_count.value !== null && <><dt>Good / average / bad matches</dt><dd><MeasureValue measure={s.good_day_count} digits={0} bare /> / <MeasureValue measure={s.average_day_count} digits={0} bare /> /{' '}
          <MeasureValue measure={s.bad_day_count} digits={0} bare /></dd></>}
        {s.score_stddev.value !== null && <><dt>Usual swing up or down</dt><dd><MeasureValue measure={s.score_stddev} unit="points" bare /></dd></>}
        {view.auto_points.this_event.value !== null && <><dt>Alliance auto points</dt><dd><MeasureValue measure={view.auto_points.this_event} /></dd></>}
        {s.reliability_score.value !== null && <><dt>Matches with a result</dt><dd><MeasureValue measure={s.reliability_score} digits={0} bare />%</dd></>}
        {imported && <><ScoutingLine label="Defense" view={view.defense} /><ScoutingLine label="Feeding" view={view.feeding} /></>}
      </dl>
      {imported && <p className="small muted">Defense and feeding here come from imported scouting, never from scores.</p>}
    </section>
  )
}

function HistoryView({ data, team }: { data: EventMatchesResponse; team: number }) {
  const { mine, played, wins, ties, losses, disqualified, noWinner, points } = teamResults(data, team)
  const untimed = mine.filter((m) => m.result_withheld_reason === 'no_scheduled_time').length
  const surrogate = played.filter((m) => m.surrogate_team_numbers?.includes(team)).length
  return (
    <section className="card" aria-labelledby="history-heading">
      <h2 id="history-heading">Matches at this event</h2>
      {mine.length === 0 ? <p className="empty">No matches for this team yet.</p> : (
        <>
          <p>{played.length} played: {wins} won, {ties} tied, {losses} lost
            {disqualified > 0 && <span className="muted"> · {disqualified} disqualified (not counted as won or lost)</span>}
            {noWinner > 0 && <span className="muted"> · {noWinner} without a recorded winner</span>}
            {mine.length > played.length && <span className="muted"> · {mine.length - played.length} without a result yet</span>}.</p>
          {surrogate > 0 && <p className="small muted">{surrogate === 1 ? 'One of these was' : `${surrogate} of these were`} played
            as a surrogate, which does not count for this team's ranking.</p>}
          {untimed > 0 && <p className="small">{untimed} match{untimed === 1 ? ' has' : 'es have'} no scheduled time, so
            {untimed === 1 ? ' it is' : ' they are'} left out here and in the numbers above.</p>}
          <BarChart title="Alliance score in each match" unit="points" points={points} digits={0} />
          <div className="table-scroll stack-on-phone match-list">
            <table className="grid compact">
              <caption className="visually-hidden">Team {team}'s matches</caption>
              <thead><tr><th scope="col">Match</th><th scope="col">Scheduled</th><th scope="col">Alliances</th><th scope="col">Result</th></tr></thead>
              <tbody>
                {mine.map((m) => (
                  <tr key={m.match_key}>
                    <th scope="row"><PageLink to={matchPath(m.match_key)}>{matchLabel(m)}</PageLink>
                      {m.surrogate_team_numbers?.includes(team) && <span className="muted small"> surrogate</span>}</th>
                    <td><When value={m.scheduled_time} /></td>
                    <td><AllianceTeams teams={m.red_team_numbers} eventKey={data.event_key} tone="red" />{' '}
                      <AllianceTeams teams={m.blue_team_numbers} eventKey={data.event_key} tone="blue" /></td>
                    <td><ResultCell match={m} /></td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        </>
      )}
    </section>
  )
}
