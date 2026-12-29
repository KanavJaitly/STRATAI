import { OursMark } from '../../team/OursMark'
import { ourRowClass, useOurTeam } from '../../team/ours'
import { useMemo, useState } from 'react'
import { useParams } from 'react-router-dom'

import { dashboardApi } from '../../api/dashboard'
import type { EventAnalysisResponse, EventMatchesResponse, EventTeamsResponse, LabelledTeams, Measure, QualificationForecastResponse, TeamStrengthView, Validation } from '../../api/generated'
import { useAuth } from '../../auth/authState'
import { DataFreshness } from '../../components/DataFreshness'
import { useResource } from '../../components/useResource'
import { PredictionScorecardCard } from '../../workspace/PredictionScorecard'
import { RobotTypes } from '../../workspace/RobotTypes'
import { AsOfControl } from '../asOf'
import { PageLink } from '../../auth/guards'
import { AllianceTeams, PageHeader, TabPanel, Tabs, TeamChip } from '../common'
import { Absent, CalibratedProbabilityView, EpaSourceNote, MeasureValue, ResourceView, ValidationBadge, When } from '../display'
import { useAsOf } from '../asOfParams'
import { ResultCell } from '../common'
import { epaText, formatNumber, SCORE_RATING, sharedAbsence } from '../labels'
import { matchLabel, matchPath, reportPath, seasonOf, teamPath } from '../routing'
import { useTab } from '../useTab'

const TABS = [
  { id: 'rankings', label: 'Rankings' },
  { id: 'teams', label: 'Teams' },
  { id: 'matches', label: 'Matches' },
  { id: 'forecast', label: 'Forecast' },
]
const TYPES_TAB = { id: 'robot-types', label: 'Robot types' }

/** A tab's data is fetched the first time the tab is opened, then kept (no refetch on switching back). */
function useVisited(active: string): [(id: string) => boolean, () => void] {
  const [visited, setVisited] = useState<Set<string>>(() => new Set([active]))
  if (!visited.has(active)) setVisited(new Set([...visited, active]))
  // forget: only the open tab counts as visited again, so new results reload it now and the others when opened.
  return [(id) => visited.has(id) || id === active, () => setVisited(new Set([active]))]
}

export function EventPage() {
  const eventKey = useParams().eventKey ?? ''
  const [asOf] = useAsOf()
  // The robot types come from the team's scouting, so only members who may read it get the tab.
  const tabs = useAuth().can('scouting_view') ? [...TABS, TYPES_TAB] : TABS
  const [tab, setTab] = useTab(tabs)
  const [visited, forgetOtherTabs] = useVisited(tab)
  const season = seasonOf(eventKey)
  const events = useResource((signal) => dashboardApi.events(season ?? 0, signal), `events:${season}`, season !== null)
  const event = events.data?.events.find((e) => e.event_key === eventKey)

  const analysis = useResource((s) => dashboardApi.eventAnalysis(eventKey, asOf, s), `analysis:${eventKey}:${asOf}`,
    visited('rankings'))
  const teams = useResource((s) => dashboardApi.eventTeams(eventKey, s), `teams:${eventKey}`, visited('teams'))
  const matches = useResource((s) => dashboardApi.eventMatches(eventKey, asOf, s), `matches:${eventKey}:${asOf}`,
    visited('matches'))
  const forecast = useResource((s) => dashboardApi.qualificationForecast(eventKey, asOf, s),
    `forecast:${eventKey}:${asOf}`, visited('forecast'))

  const update = () => {
    forgetOtherTabs()
    for (const resource of [analysis, teams, matches, forecast]) resource.refresh()
  }

  return (
    <>
      <PageHeader
        crumbs={[{ to: season ? `/?season=${season}` : '/', label: season ? `${season} events` : 'Events' }]}
        title={event?.name ?? eventKey}
        subtitle={<><code>{eventKey}</code>{event?.start_date && <> · {event.start_date}{event.end_date && event.end_date !== event.start_date ? ` – ${event.end_date}` : ''}</>}
          {event && [event.city, event.state_province, event.country].some(Boolean) && <> · {[event.city, event.state_province, event.country].filter(Boolean).join(', ')}</>}</>}
        actions={<span className="header-actions">
          <PageLink hideWhenBlocked className="button-link" to={`/alliance-selection/live?event=${encodeURIComponent(eventKey)}`}>Live alliance selection</PageLink>
          <PageLink hideWhenBlocked className="button-link" to={`/events/${encodeURIComponent(eventKey)}/strategy-lab`}>Strategy lab</PageLink>
        </span>}
      />
      <DataFreshness eventKey={eventKey} onChanged={asOf ? undefined : update} />
      <AsOfControl defaultNote="Leave empty to see everything up to now." />
      {tab === 'teams' && <p className="small muted">The team list is the same whatever time you choose.</p>}
      <Tabs tabs={tabs} active={tab} onSelect={setTab} label="Event views" />
      {tab === 'rankings' && <TabPanel id="rankings"><ResourceView resource={analysis} what="Rankings"
        loadingText="Working out the rankings (this can take several seconds)…">
        {(data) => <AnalysisView data={data} eventKey={eventKey} />}</ResourceView></TabPanel>}
      {tab === 'teams' && <TabPanel id="teams"><ResourceView resource={teams} what="Teams">
        {(data) => <TeamsView data={data} />}</ResourceView></TabPanel>}
      {tab === 'matches' && <TabPanel id="matches">
        <PredictionScorecardCard eventKey={eventKey} asOf={asOf} />
        <ResourceView resource={matches} what="Matches">
          {(data) => <MatchesView data={data} asOf={asOf} />}</ResourceView></TabPanel>}
      {tab === 'forecast' && <TabPanel id="forecast"><ResourceView resource={forecast} what="Forecast">
        {(data) => <ForecastView data={data} />}</ResourceView></TabPanel>}
      {tab === 'robot-types' && <TabPanel id="robot-types"><RobotTypes eventKey={eventKey} asOf={asOf} /></TabPanel>}
    </>
  )
}

function Labelled({ title, teams, eventKey, note }: { title: string; teams: LabelledTeams; eventKey: string; note?: string }) {
  return (
    <div className="contender-group">
      <h3>{title}</h3>
      <p className="small"><ValidationBadge validation={{ status: teams.validation_status }} compact /></p>
      {teams.team_numbers.length
        ? <p className="chips">{teams.team_numbers.map((t) => <TeamChip key={t} team={t} eventKey={eventKey} />)}</p>
        : <p className="muted">None.</p>}
      <p className="small muted">{note ?? teams.evidence}</p>
    </div>
  )
}

export function AnalysisView({ data, eventKey }: { data: EventAnalysisResponse; eventKey: string }) {
  const ordering = data.ordering
  const fromScores = ordering.model === SCORE_RATING
  const ours = useOurTeam()
  const columns: { name: string; of: (v: TeamStrengthView) => Measure; digits?: number }[] = [
    { name: 'EPA total', of: (v) => v.epa.total }, { name: 'Average score', of: (v) => v.scoring.average_score },
    { name: 'Consistency', of: (v) => v.scoring.consistency_rating },
    { name: 'Reliability', of: (v) => v.scoring.reliability_score },
    { name: 'Defense', of: (v) => v.defense.score, digits: 2 },
  ]
  const shared = Object.fromEntries(columns.map((c) => [c.name, sharedAbsence(data.team_comparison.teams.map(c.of))]))
  const [sortKey, setSortKey] = useState('team_number')
  const [descending, setDescending] = useState(false)
  const sorted = useMemo(() => {
    const column = columns.find((c) => c.name === sortKey)
    const sign = descending ? -1 : 1
    return [...data.team_comparison.teams].sort((a, b) => {
      if (!column) return sign * (a.team_number - b.team_number)
      const av = column.of(a).value
      const bv = column.of(b).value
      if (av === null && bv === null) return a.team_number - b.team_number
      if (av === null) return 1 // absent values sort last in either direction, never as zero
      if (bv === null) return -1
      return sign * (av - bv) || a.team_number - b.team_number
    })
  }, [data.team_comparison.teams, sortKey, descending]) // eslint-disable-line react-hooks/exhaustive-deps
  return (
    <>
      <section className="card" aria-labelledby="ordering-heading">
        <div className="card-head">
          <h2 id="ordering-heading">Predicted rankings</h2>
          <ValidationBadge validation={{ status: ordering.validation_status }} compact />
        </div>
        <p className="small">
          Ordered by <strong>{fromScores ? 'team ratings from match scores' : ordering.model === 'raw_epa' ? 'EPA' : 'the trained ranking model'}</strong>
          {!fromScores && ordering.switch_time && <> · EPA alone is used until <When value={ordering.switch_time} />, then the trained ranking model
          ({ordering.switch_point_passed ? 'now in use' : 'not yet'})</>}. Using results up to <When value={data.as_of} />.
        </p>
        <p className="small muted">{ordering.evidence}</p>
        <div className="table-scroll">
          <table className="grid compact">
            <caption className="visually-hidden">Predicted ranking, {ordering.teams.length} teams</caption>
            <thead><tr><th scope="col">Rank</th><th scope="col">Team</th><th scope="col">Score</th>{!fromScores && <th scope="col">EPA source</th>}</tr></thead>
            <tbody>
              {ordering.teams.map((t) => (
                <tr key={t.team_number} className={ourRowClass(t.team_number, ours)}>
                  <td>{t.score === null ? <Absent reason="not ranked" /> : t.rank}</td>
                  <th scope="row"><PageLink to={teamPath(eventKey, t.team_number)}>{t.team_number}</PageLink>
                    <OursMark team={t.team_number} ours={ours} /></th>
                  <td>{t.score === null ? <Absent reason={fromScores ? 'no score (no match on record)' : 'no score (no EPA)'} /> : formatNumber(t.score, 2)}</td>
                  {!fromScores && <td className="small">{t.epa_value_source ? epaText(t.epa_value_source) : <Absent />}{t.epa_source_event_key ? ` · ${t.epa_source_event_key}` : ''}
                    {t.epa_source_state ? ` · ${epaText(t.epa_source_state)}` : ''}</td>}
                </tr>
              ))}
            </tbody>
          </table>
        </div>
        <p className="small muted">The score is only used to put teams in order.
          {fromScores && ' 0 is an average team; above 0 is stronger.'}</p>
      </section>
      <section className="card" aria-labelledby="contenders-heading">
        <h2 id="contenders-heading">Playoff contenders</h2>
        <div className="two-col">
          <Labelled title="Likely alliance captains" teams={data.captain_candidates} eventKey={eventKey} />
          <Labelled title="Strongest teams" teams={data.strongest_teams} eventKey={eventKey}
            note="The top of the predicted order above. It does not say how likely a team is to win the event." />
        </div>
      </section>
      <section className="card" aria-labelledby="comparison-heading">
        <div className="card-head">
          <h2 id="comparison-heading">Team comparison</h2>
          <ValidationBadge validation={{ status: data.team_comparison.validation_status }} compact />
        </div>
        <div className="sort-controls">
          <label className="inline">Sort by
            <select value={sortKey} onChange={(e) => setSortKey(e.target.value)}>
              <option value="team_number">Team number</option>
              {columns.map((c) => <option key={c.name} value={c.name}>{c.name}</option>)}
            </select>
          </label>{' '}
          <label className="inline">Order
            <select value={descending ? 'desc' : 'asc'} onChange={(e) => setDescending(e.target.value === 'desc')}>
              <option value="asc">Lowest to highest</option>
              <option value="desc">Highest to lowest</option>
            </select>
          </label>
        </div>
        <div className="table-scroll">
          <table className="grid compact">
            <caption className="visually-hidden">Strength of every attending team</caption>
            <thead><tr><th scope="col">Team</th><th scope="col">EPA total</th><th scope="col">Average score</th>
              <th scope="col">Consistency</th><th scope="col">Reliability</th><th scope="col">Defense</th></tr></thead>
            <tbody>
              {sorted.map((v) => (
                <tr key={v.team_number} className={ourRowClass(v.team_number, ours)}>
                  <th scope="row"><PageLink to={teamPath(eventKey, v.team_number)}>{v.team_number}</PageLink>
                    <OursMark team={v.team_number} ours={ours} /></th>
                  {columns.map((c) => <td key={c.name}><MeasureValue measure={c.of(v)} digits={c.digits} hideReason={!!shared[c.name]} /></td>)}
                </tr>
              ))}
            </tbody>
          </table>
        </div>
        {columns.filter((c) => shared[c.name]).map((c) => (
          <p key={c.name} className="small">{c.name}, every team: <Absent reason={shared[c.name]} /></p>
        ))}
        <p className="small muted"><strong>EPA</strong> is how many points a robot usually adds to its alliance. <strong>Average
          score</strong> is the whole alliance&apos;s. <strong>Consistency</strong> (0–100) is higher when scores change less from match to match.
          <strong> Reliability</strong> (0–100) is the share of its scheduled matches that have a result; it does not count breakdowns.
          <strong> Defense</strong> (0–5) comes only from scouting.</p>
      </section>
      <EpaSourceNote epa={data.epa} />
    </>
  )
}

function TeamsView({ data }: { data: EventTeamsResponse }) {
  const ours = useOurTeam()
  const [search, setSearch] = useState('')
  const needle = search.trim().toLowerCase()
  const shown = data.teams.filter((t) => !needle || String(t.team_number).includes(needle)
    || (t.name ?? '').toLowerCase().includes(needle))
  return (
    <section className="card" aria-labelledby="teams-heading">
      <div className="card-head">
        <h2 id="teams-heading">Teams ({data.teams.length})</h2>
        <ValidationBadge validation={data.validation} compact />
      </div>
      <label className="inline">Find a team
        <input type="search" value={search} onChange={(e) => setSearch(e.target.value)} placeholder="number or name" />
      </label>
      {shown.length === 0 ? <p className="empty">{data.teams.length ? `No team matches “${search}”.` : 'No teams are listed for this event yet.'}</p> : (
        <div className="table-scroll">
          <table className="grid compact">
            <caption className="visually-hidden">Teams at {data.event_key}</caption>
            <thead><tr><th scope="col">Team</th><th scope="col">Name</th><th scope="col">From</th><th scope="col">Rookie year</th></tr></thead>
            <tbody>
              {shown.map((t) => (
                <tr key={t.team_number} className={ourRowClass(t.team_number, ours)}>
                  <th scope="row"><PageLink to={teamPath(data.event_key, t.team_number)}>{t.team_number}</PageLink>
                    <OursMark team={t.team_number} ours={ours} /></th>
                  <td>{t.name ?? <Absent reason="no details" />}</td>
                  <td>{[t.city, t.state_province, t.country].filter(Boolean).join(', ') || <Absent />}</td>
                  <td>{t.rookie_year ?? <Absent />}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
    </section>
  )
}

function MatchesView({ data, asOf }: { data: EventMatchesResponse; asOf: string | null }) {
  const ours = useOurTeam()
  const plays = (m: { red_team_numbers: number[]; blue_team_numbers: number[] }) =>
    ours !== null && (m.red_team_numbers.includes(ours) || m.blue_team_numbers.includes(ours))
  const [level, setLevel] = useState('all')
  const levels = [...new Set(data.matches.map((m) => m.competition_level ?? 'unknown'))]
  const shown = data.matches.filter((m) => level === 'all' || (m.competition_level ?? 'unknown') === level)
  return (
    <section className="card" aria-labelledby="matches-heading">
      <div className="card-head">
        <h2 id="matches-heading">Matches ({data.matches.length})</h2>
        <ValidationBadge validation={data.validation} compact />
      </div>
      <p className="small muted">Showing results up to <When value={data.as_of} />.{asOf && ' Later results are hidden, and so are playoff matches until alliance selection was done.'}</p>
      {levels.length > 1 && (
        <label className="inline">Show
          <select value={level} onChange={(e) => setLevel(e.target.value)}>
            <option value="all">All</option>
            {levels.map((l) => <option key={l} value={l}>{l.charAt(0).toUpperCase() + l.slice(1)}</option>)}
          </select>
        </label>
      )}
      {shown.length === 0 ? <p className="empty">No matches yet.</p> : (
        <div className="table-scroll">
          <table className="grid compact">
            <caption className="visually-hidden">Matches at {data.event_key}</caption>
            <thead><tr><th scope="col">Match</th><th scope="col">Scheduled</th><th scope="col">Red</th><th scope="col">Blue</th>
              <th scope="col">Result</th><th scope="col">Pre-match</th></tr></thead>
            <tbody>
              {shown.map((m) => (
                <tr key={m.match_key} className={plays(m) ? 'row-ours' : undefined}>
                  <th scope="row"><PageLink to={matchPath(m.match_key)}>{matchLabel(m)}</PageLink></th>
                  <td><When value={m.scheduled_time} /></td>
                  <td><AllianceTeams teams={m.red_team_numbers} eventKey={data.event_key} tone="red" /></td>
                  <td><AllianceTeams teams={m.blue_team_numbers} eventKey={data.event_key} tone="blue" /></td>
                  <td><ResultCell match={m} /></td>
                  <td><PageLink hideWhenBlocked to={reportPath(m.match_key, asOf)} aria-label={`Pre-match report for ${matchLabel(m)}`}>Report</PageLink></td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
    </section>
  )
}

/** A team's two labels (expected wins, likely range), as one when they say the same. */
function teamLabels(t: QualificationForecastResponse['teams'][number]): Validation[] {
  const wins = { status: t.record_validation_status, reasons: t.record_not_validated_reason ? [t.record_not_validated_reason] : [] }
  const range = { status: t.range_validation_status, reasons: t.range_not_validated_reason ? [t.range_not_validated_reason] : [] }
  return JSON.stringify(wins) === JSON.stringify(range) ? [wins] : [wins, range]
}

function ForecastLabels({ labels }: { labels: Validation[] }) {
  return labels.length === 1 ? <ValidationBadge validation={labels[0]} />
    : <>Wins: <ValidationBadge validation={labels[0]} /> Range: <ValidationBadge validation={labels[1]} /></>
}

function ForecastView({ data }: { data: QualificationForecastResponse }) {
  const fromScores = data.matches[0]?.win_probability.model.model_type === SCORE_RATING
  // The labels are usually the same on every row: said once above the table, else in each row.
  const labels = data.teams.map((t) => teamLabels(t))
  const sameLabels = labels.length > 0 && labels.every((l) => JSON.stringify(l) === JSON.stringify(labels[0]))
  const chances = data.matches.map((m) => m.win_probability.validation)
  const sameChances = chances.length > 0 && chances.every((c) => JSON.stringify(c) === JSON.stringify(chances[0]))
  const ours = useOurTeam()
  return (
    <>
      <section className="card" aria-labelledby="records-heading">
        <h2 id="records-heading">Expected wins</h2>
        {sameLabels && <p className="small"><ForecastLabels labels={labels[0]} /></p>}
        <p className="small muted">{data.record_evidence}</p>
        <p className="small muted">{data.range_evidence}</p>
        {data.low_confidence && <p className="notice notice-warn">{fromScores
          ? 'Less certain: a team here has played fewer than 3 matches this season.'
          : `Less certain: it is early in the season (week ${data.statbotics_week ?? 'unknown'}).`}</p>}
        <div className="table-scroll">
          <table className="grid compact">
            <caption className="visually-hidden">Expected wins per team</caption>
            <thead><tr><th scope="col">Team</th><th scope="col">Matches</th><th scope="col">Expected wins</th>
              <th scope="col">Likely range</th>{!sameLabels && <th scope="col">How sure</th>}</tr></thead>
            <tbody>
              {data.teams.map((t) => (
                <tr key={t.team_number} className={ourRowClass(t.team_number, ours)}>
                  <th scope="row"><PageLink to={teamPath(data.event_key, t.team_number)}>{t.team_number}</PageLink>
                    <OursMark team={t.team_number} ours={ours} /></th>
                  <td>{t.qualification_matches}</td>
                  <td>{formatNumber(t.expected_wins, 1)}</td>
                  <td>{t.range80_low}–{t.range80_high}</td>
                  {!sameLabels && <td><ForecastLabels labels={teamLabels(t)} /></td>}
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      </section>
      <section className="card" aria-labelledby="forecast-matches-heading">
        <h2 id="forecast-matches-heading">Qualification matches</h2>
        {sameChances && <p className="small"><ValidationBadge validation={chances[0]} /></p>}
        <div className="table-scroll">
          <table className="grid compact">
            <caption className="visually-hidden">Chance to win in each qualification match</caption>
            <thead><tr><th scope="col">Match</th><th scope="col">Scheduled</th><th scope="col">Red</th><th scope="col">Blue</th><th scope="col">Chance to win</th></tr></thead>
            <tbody>
              {data.matches.map((m) => (
                <tr key={m.match_key} className={ours !== null && (m.red_team_numbers.includes(ours) || m.blue_team_numbers.includes(ours)) ? 'row-ours' : undefined}>
                  <th scope="row"><PageLink to={matchPath(m.match_key)}>{(m.match_key.split('_')[1] ?? m.match_key).replace(/^qm(\d+)$/, 'Qual $1')}</PageLink></th>
                  <td><When value={m.scheduled_time} /></td>
                  <td><AllianceTeams teams={m.red_team_numbers} eventKey={data.event_key} tone="red" /></td>
                  <td><AllianceTeams teams={m.blue_team_numbers} eventKey={data.event_key} tone="blue" /></td>
                  <td><CalibratedProbabilityView value={m.win_probability} reasonsAbove={sameChances} /></td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      </section>
      {!fromScores && <EpaSourceNote epa={data.epa} />}
    </>
  )
}
