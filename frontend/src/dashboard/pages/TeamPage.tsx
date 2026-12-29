import { Link, useLocation, useParams, useSearchParams } from 'react-router-dom'

import { explorer } from '../../api/client'
import { dashboardApi } from '../../api/dashboard'
import type { EventMatchesResponse, ScoutingView, TeamMetricsResponse, TeamStrengthView, Validation } from '../../api/generated'
import { DataFreshness } from '../../components/DataFreshness'
import { useResource } from '../../components/useResource'
import { useOurTeam } from '../../team/ours'
import { SkillsGraph } from '../../workspace/SkillsGraph'
import { TeamNotebook } from '../../workspace/TeamNotebook'
import { AsOfControl } from '../asOf'
import { MatchVideo } from '../MatchVideo'
import { BarChart, type ChartPoint } from '../charts'
import { teamResults } from '../teamResults'
import { TeamSeasonView } from '../TeamSeason'
import { AllianceTeams, PageHeader } from '../common'
import { Absent, EpaSourceNote, MeasureValue, ResourceView, ValidationBadge, When } from '../display'
import { useAsOf } from '../asOfParams'
import { ResultCell } from '../common'
import { epaSourceText, formatNumber } from '../labels'
import { useEventName } from '../../workspace/events'
import { FROM_LIVE_DRAFT, liveDraftPath, matchLabel, matchPath, seasonOf } from '../routing'

export function TeamPage() {
  const params = useParams()
  const eventKey = params.eventKey ?? ''
  const team = Number(params.team)
  const [asOf] = useAsOf()
  const valid = Number.isInteger(team) && team > 0
  const strength = useResource((s) => dashboardApi.teamStrength(team, eventKey, asOf, s), `strength:${team}:${eventKey}:${asOf}`, valid)
  const metrics = useResource((s) => dashboardApi.teamMetrics(team, eventKey, s), `metrics:${team}:${eventKey}`, valid)
  const matches = useResource((s) => dashboardApi.eventMatches(eventKey, asOf, s), `matches:${eventKey}:${asOf}`, valid)
  const season = seasonOf(eventKey)
  // Where the team stands now, so not shown for a past moment.
  const teamSeason = useResource(() => explorer.teamSeason(team, season ?? 0), `season:${team}:${season}`, valid && season !== null && !asOf)
  const ours = useOurTeam()
  const eventName = useEventName(valid ? eventKey : '')
  const back = <BackToLiveDraft />

  if (!valid) return <>{back}<PageHeader title="Team not found" subtitle={`“${params.team}” is not a team number.`} /></>
  return (
    <>
      {back}
      <PageHeader title={`Team ${team}`}
        crumbs={[{ to: season ? `/?season=${season}` : '/', label: season ? `${season} events` : 'Events' },
          { to: `/events/${encodeURIComponent(eventKey)}`, label: eventName }]}
        subtitle={<>{team === ours && <span className="ours-tag">Our team</span>}At <Link to={`/events/${encodeURIComponent(eventKey)}`}>{eventName}</Link></>} />
      <DataFreshness eventKey={eventKey} onChanged={() => {
        metrics.refresh()
        if (!asOf) { strength.refresh(); matches.refresh(); teamSeason.refresh() }
      }} />
      <AsOfControl defaultNote="Leave empty to see everything up to now." />
      <ResourceView resource={strength} what="Team strength">
        {(data) => <><StrengthView view={data.strength} /><EpaSourceNote epa={data.epa} /></>}
      </ResourceView>
      <SkillsGraph key={`${eventKey}:${team}`} eventKey={eventKey} team={team} asOf={asOf} />
      {!asOf && <TeamNotebook eventKey={eventKey} team={team} />}
      {!asOf && <MatchVideo eventKey={eventKey} team={team} />}
      <ResourceView resource={matches} what="Match history">
        {(data) => <HistoryView data={data} team={team} />}
      </ResourceView>
      {!asOf && season !== null && (
        <ResourceView resource={teamSeason} what="Events this season">
          {(data) => <TeamSeasonView data={data} eventKey={eventKey} />}
        </ResourceView>
      )}
      <ResourceView resource={metrics} what="Whole-event numbers">
        {(data) => <StoredMetricsView data={data} />}
      </ResourceView>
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

function ScoutingRow({ label, view }: { label: string; view: ScoutingView }) {
  return (
    <tr>
      <th scope="row">{label}</th>
      <td><MeasureValue measure={view.score} digits={1} of="report" /></td>
      <td>{view.score.value === null ? <Absent /> : view.agreement.value === null ? <Absent reason={view.agreement.absent_reason} /> : `${Math.round(view.agreement.value * 100)}%`}</td>
      <td><ValidationBadge validation={{ status: view.validation_status }} compact /></td>
    </tr>
  )
}

/** The P5-M3 strength view of one team at one moment (also used by the pre-match report). */
export function StrengthView({ view, compact = false, level = 2 }: { view: TeamStrengthView; compact?: boolean;
  /** The heading level of the view's title; its parts are one level below (the report nests it under an h2). */
  level?: 2 | 3 }) {
  const epa = view.epa
  const s = view.scoring
  const Title = `h${level}` as 'h2' | 'h3'
  const Part = `h${level + 1}` as 'h3' | 'h4'
  const epaParts = [epa.total, epa.auto, epa.teleop, epa.endgame]
  // When every EPA part is absent for one reason, the reason is stated once instead of in each cell.
  const sharedEpaReason = epaParts.every((m) => m.value === null && m.absent_reason === epa.total.absent_reason)
    && !epa.withheld_reason ? epa.total.absent_reason : null
  const source = epaSourceText(epa, view.event_key)
  const autoPoints: ChartPoint[] = view.auto_points.season_by_event.map((e) => ({
    label: e.event_key, value: e.average_auto_points.value, note: e.average_auto_points.absent_reason,
  }))
  return (
    <section className="card" aria-labelledby={`strength-${view.team_number}`}>
      <div className="card-head">
        <Title id={`strength-${view.team_number}`}>{compact ? `Team ${view.team_number}` : 'Strength'}</Title>
        <span className="small muted">using results up to <When value={view.as_of} /></span>
      </div>
      <Part>EPA</Part>
      <p className="small"><ValidationBadge validation={{ status: epa.validation_status ?? 'descriptive' }} compact /></p>
      {epa.withheld_reason && <p className="small">No EPA: <Absent reason={epa.withheld_reason} /></p>}
      {sharedEpaReason && <p className="small">No EPA: <Absent reason={sharedEpaReason} /></p>}
      <dl className="facts">
        <dt>Total</dt><dd><MeasureValue measure={epa.total} hideReason={!!sharedEpaReason || !!epa.withheld_reason} /></dd>
        <dt>Auto</dt><dd><MeasureValue measure={epa.auto} hideReason={!!sharedEpaReason || !!epa.withheld_reason} /></dd>
        <dt>Teleop</dt><dd><MeasureValue measure={epa.teleop} hideReason={!!sharedEpaReason || !!epa.withheld_reason} /></dd>
        <dt>Endgame</dt><dd><MeasureValue measure={epa.endgame} hideReason={!!sharedEpaReason || !!epa.withheld_reason} /></dd>
        <dt>From</dt><dd className="small">{source || <Absent />}</dd>
      </dl>
      <p className="small muted">EPA is how many points this robot usually adds to its alliance in a match. It comes from the
        last event the team finished, not from this one. For an old event that can be a later one: use “Look back to” above to
        see what was known then.</p>
      <Part>Scoring at this event</Part>
      <p className="small"><ValidationBadge validation={{ status: s.validation_status ?? 'descriptive' }} compact /></p>
      <dl className="facts">
        <dt>Average score</dt><dd><MeasureValue measure={s.average_score} /></dd>
        <dt>Usual swing up or down</dt><dd><MeasureValue measure={s.score_stddev} unit="points" bare /></dd>
        <dt>Consistency (0–100)</dt><dd><MeasureValue measure={s.consistency_rating} bare /></dd>
        <dt>Reliability (0–100)</dt><dd><MeasureValue measure={s.reliability_score} bare /></dd>
        <dt>Good / average / bad matches</dt><dd>
          {s.good_day_count.value === null ? <Absent reason={s.good_day_count.absent_reason} />
            : <><MeasureValue measure={s.good_day_count} digits={0} bare /> / <MeasureValue measure={s.average_day_count} digits={0} bare /> / <MeasureValue measure={s.bad_day_count} digits={0} bare /></>}</dd>
        <dt>Matches scheduled so far</dt><dd>{s.matches_considered}</dd>
        <dt>Alliance auto points</dt><dd><MeasureValue measure={view.auto_points.this_event} /></dd>
      </dl>
      <p className="small muted">Scores are the whole alliance&apos;s, not this robot&apos;s alone. Consistency is higher when
        scores change less from match to match. Reliability is the share of its scheduled matches that have a result; it does
        not count breakdowns.</p>
      <Part>Defense and feeding</Part>
      <div className="table-scroll">
        <table className="grid compact">
          <caption className="visually-hidden">Defense and feeding ratings for team {view.team_number}</caption>
          <thead><tr><th scope="col">Skill</th><th scope="col">Rating (0–5)</th><th scope="col">Ratings agree</th><th scope="col">Good to know</th></tr></thead>
          <tbody>
            <ScoutingRow label="Defense" view={view.defense} />
            <ScoutingRow label="Feeding" view={view.feeding} />
          </tbody>
        </table>
      </div>
      <p className="small muted">Only from the scouting data an administrator imported, never guessed from scores. What our own
        scouts wrote is not counted here; signed-in members who may see it find it under “Our scouting”.</p>
      {!compact && autoPoints.length > 0 && (
        <BarChart title="Average alliance auto points at each event this season" unit="points" points={autoPoints} />
      )}
    </section>
  )
}

function HistoryView({ data, team }: { data: EventMatchesResponse; team: number }) {
  const { mine, played, wins, ties, losses, disqualified, noWinner, points } = teamResults(data, team)
  const untimed = mine.filter((m) => m.result_withheld_reason === 'no_scheduled_time').length
  const surrogate = played.filter((m) => m.surrogate_team_numbers?.includes(team)).length
  return (
    <section className="card" aria-labelledby="history-heading">
      <div className="card-head">
        <h2 id="history-heading">Matches at this event</h2>
        <ValidationBadge validation={data.validation} compact />
      </div>
      {mine.length === 0 ? <p className="empty">No matches for this team yet.</p> : (
        <>
          <p>{played.length} played: {wins} won, {ties} tied, {losses} lost
            {disqualified > 0 && <span className="muted"> · {disqualified} disqualified (not counted as won or lost)</span>}
            {noWinner > 0 && <span className="muted"> · {noWinner} without a recorded winner</span>}
            {mine.length > played.length && <span className="muted"> · {mine.length - played.length} without a result yet</span>}.</p>
          {surrogate > 0 && <p className="small muted">{surrogate === 1 ? 'One of these was' : `${surrogate} of these were`} played
            as a surrogate, which does not count for this team's ranking.</p>}
          {untimed > 0 && <p className="small">{untimed} match{untimed === 1 ? ' has' : 'es have'} no scheduled time, so
            {untimed === 1 ? ' it is' : ' they are'} left out here and in Strength. The whole-event numbers below
            include {untimed === 1 ? 'it' : 'them'} once played.</p>}
          <BarChart title="Alliance score in each match" unit="points" points={points} digits={0} />
          <div className="table-scroll">
            <table className="grid compact">
              <caption className="visually-hidden">Team {team}'s matches</caption>
              <thead><tr><th scope="col">Match</th><th scope="col">Scheduled</th><th scope="col">Alliances</th><th scope="col">Result</th></tr></thead>
              <tbody>
                {mine.map((m) => (
                  <tr key={m.match_key}>
                    <th scope="row"><Link to={matchPath(m.match_key)}>{matchLabel(m)}</Link>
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

function v(value: number | null | undefined, digits = 1) {
  return value === null || value === undefined ? <Absent /> : formatNumber(value, digits)
}

function percent(value: number | null | undefined) {
  return value === null || value === undefined ? <Absent /> : `${Math.round(value * 100)}%`
}

function StoredLabel({ validation }: { validation: Validation }) {
  return <ValidationBadge validation={validation} />
}

function StoredMetricsView({ data }: { data: TeamMetricsResponse }) {
  const s = data.scoring
  const df = data.defense_feeding
  return (
    <section className="card" aria-labelledby="metrics-heading">
      <div className="card-head">
        <h2 id="metrics-heading">Whole-event numbers</h2>
        <span className="small muted">worked out <When value={data.computed_at} /></span>
      </div>
      <p className="small muted">Every match at this event, even ones after a time chosen above.</p>
      <h3>Scoring</h3>
      <StoredLabel validation={data.validation.scoring} />
      <dl className="facts">
        <dt>Matches played / scheduled</dt><dd>{s.matches_used} / {s.matches_scheduled}</dd>
        <dt>Average score</dt><dd>{v(s.average_score)}</dd>
        <dt>Usual swing up or down</dt><dd>{v(s.score_stddev)}</dd>
        <dt>Consistency (0–100)</dt><dd>{v(s.consistency_rating)}</dd>
        <dt>Reliability (0–100)</dt><dd>{v(s.reliability_score)}</dd>
        <dt>Good / average / bad matches</dt><dd>{v(s.good_day_count, 0)} / {v(s.average_day_count, 0)} / {v(s.bad_day_count, 0)}</dd>
      </dl>
      <h3>Defense</h3>
      <StoredLabel validation={data.validation.defense} />
      <dl className="facts">
        <dt>Rating (0–5)</dt><dd>{df.defense_insufficient_data ? <Absent reason="insufficient_data" /> : v(df.defense_score, 2)}</dd>
        <dt>Scouting reports</dt><dd>{df.defense_observation_count}</dd>
        <dt>Ratings agree</dt><dd>{percent(df.defense_agreement)}</dd>
      </dl>
      <h3>Feeding</h3>
      <StoredLabel validation={data.validation.feeding} />
      <dl className="facts">
        <dt>Rating (0–5)</dt><dd>{df.feeding_insufficient_data ? <Absent reason="insufficient_data" /> : v(df.feeding_score, 2)}</dd>
        <dt>Scouting reports</dt><dd>{df.feeding_observation_count}</dd>
        <dt>Ratings agree</dt><dd>{percent(df.feeding_agreement)}</dd>
      </dl>
    </section>
  )
}
