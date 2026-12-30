import { useMemo, useState } from 'react'
import { useParams } from 'react-router-dom'

import { dashboardApi } from '../../api/dashboard'
import type { EventAnalysisResponse, EventMatchesResponse, EventTeamsResponse, Measure, QualificationForecastResponse, ScheduledMatchOut, TeamStrengthView } from '../../api/generated'
import { eventStandings, predictionScorecard, type PredictionScorecard, type Standing } from '../../auth/api'
import { useAuth } from '../../auth/authState'
import { PageLink } from '../../auth/guards'
import { DataFreshness } from '../../components/DataFreshness'
import { useResource } from '../../components/useResource'
import { OursMark } from '../../team/OursMark'
import { ourRowClass, useOurTeam } from '../../team/ours'
import { PredictionScorecardCard } from '../../workspace/PredictionScorecard'
import { RobotTypes } from '../../workspace/RobotTypes'
import { AsOfControl } from '../asOf'
import { useAsOf } from '../asOfParams'
import { AllianceTeams, PageHeader, ResultCell, TabPanel, Tabs } from '../common'
import { Absent, Chance, ChanceCell, EpaSourceNote, FieldBar, MeasureValue, ResourceView, When } from '../display'
import { dateRangeText, formatNumber, reasonText, SCORE_RATING, sentence, sharedAbsence } from '../labels'
import { PredictionNote } from '../PredictionNote'
import { levelName, matchLabel, matchPath, reportPath, seasonOf, teamPath } from '../routing'
import { useTab } from '../useTab'

const TABS = [
  { id: 'rankings', label: 'Rankings' },
  { id: 'matches', label: 'Matches' },
  { id: 'forecast', label: 'Expected wins' },
  { id: 'teams', label: 'Teams' },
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
  const { can, signedIn } = useAuth()
  // The robot types come from the team's scouting, so only members who may read it get the tab.
  const tabs = can('scouting_view') ? [...TABS, TYPES_TAB] : TABS
  const [tab, setTab] = useTab(tabs)
  const [visited, forgetOtherTabs] = useVisited(tab)
  const season = seasonOf(eventKey)
  const events = useResource((signal) => dashboardApi.events(season ?? 0, signal), `events:${season}`, season !== null)
  const event = events.data?.events.find((e) => e.event_key === eventKey)

  const analysis = useResource((s) => dashboardApi.eventAnalysis(eventKey, asOf, s), `analysis:${eventKey}:${asOf}`,
    visited('rankings'))
  const teams = useResource((s) => dashboardApi.eventTeams(eventKey, s), `teams:${eventKey}`, visited('teams') || visited('rankings'))
  // The official standings are the current ones, so they are not shown for a past moment.
  const standings = useResource(() => eventStandings(eventKey), `standings:${eventKey}`, (visited('rankings') || visited('forecast')) && signedIn && !asOf)
  const matches = useResource((s) => dashboardApi.eventMatches(eventKey, asOf, s), `matches:${eventKey}:${asOf}`,
    visited('matches'))
  const forecast = useResource((s) => dashboardApi.qualificationForecast(eventKey, asOf, s),
    `forecast:${eventKey}:${asOf}`, visited('forecast') || visited('matches'))
  const scorecard = useResource(() => predictionScorecard(eventKey, asOf), `scorecard:${eventKey}:${asOf}`,
    visited('matches') && signedIn && can('match_predictions'))

  const update = () => {
    forgetOtherTabs()
    for (const resource of [analysis, teams, standings, matches, forecast, scorecard]) resource.refresh()
  }
  const [today] = useState(() => new Date().toLocaleDateString('en-CA'))
  const last = event?.end_date ?? event?.start_date
  const over = !asOf && !!last && last < today
  const place = event && [event.city, event.state_province, event.country].filter(Boolean).join(', ')
  const dates = event && dateRangeText(event.start_date, event.end_date)
  const model = analysis.data?.ordering.model ?? forecast.data?.matches[0]?.win_probability.model.model_type

  return (
    <>
      <PageHeader
        crumbs={[{ to: season ? `/?season=${season}` : '/', label: season ? `${season} events` : 'Events' }]}
        title={event?.name ?? eventKey}
        subtitle={[dates, place].filter(Boolean).join(' · ') || undefined}
        actions={<span className="header-actions">
          <PageLink hideWhenBlocked className="button-link" to={`/alliance-selection/live?event=${encodeURIComponent(eventKey)}`}>Live alliance selection</PageLink>
          <PageLink hideWhenBlocked className="button-link" to={`/events/${encodeURIComponent(eventKey)}/strategy-lab`}>Strategy lab</PageLink>
        </span>}
      />
      <DataFreshness eventKey={eventKey} onChanged={asOf ? undefined : update} />
      <Tabs tabs={tabs} active={tab} onSelect={setTab} label="Event views" />
      {tab !== 'teams' && <PredictionNote model={model} evidence={tab === 'rankings' ? [analysis.data?.ordering.evidence]
        : tab === 'forecast' ? [forecast.data?.record_evidence, forecast.data?.range_evidence] : []} />}
      {tab === 'rankings' && <TabPanel id="rankings"><ResourceView resource={analysis} what="Rankings"
        loadingText="Working out the rankings (this can take several seconds)…">
        {(data) => <RankingsView data={data} eventKey={eventKey} names={teams.data} standings={standings.data?.teams ?? []}
          over={over} />}</ResourceView></TabPanel>}
      {tab === 'teams' && <TabPanel id="teams"><ResourceView resource={teams} what="Teams">
        {(data) => <TeamsView data={data} />}</ResourceView></TabPanel>}
      {tab === 'matches' && <TabPanel id="matches">
        <ResourceView resource={matches} what="Matches">
          {(data) => <MatchesView data={data} asOf={asOf} forecast={forecast.data} scorecard={scorecard.data} />}</ResourceView>
        <PredictionScorecardCard data={scorecard.data} error={scorecard.error} retry={async () => scorecard.reload()} /></TabPanel>}
      {tab === 'forecast' && <TabPanel id="forecast"><ResourceView resource={forecast} what="Expected wins">
        {(data) => <ForecastView data={data} standings={standings.data?.teams ?? []} />}</ResourceView></TabPanel>}
      {tab === 'robot-types' && <TabPanel id="robot-types"><RobotTypes eventKey={eventKey} asOf={asOf} /></TabPanel>}
      {tab !== 'teams' && <AsOfControl defaultNote="Leave empty to see everything up to now." />}
    </>
  )
}

const record = (s: Standing) => (s.wins === null || s.losses === null ? null : [s.wins, s.losses, s.ties ?? 0].join('-'))

interface Column { id: string; name: string; hint?: string; value: (v: TeamStrengthView) => number | null; of?: (v: TeamStrengthView) => Measure; digits?: number }

/** One table for "who is good here": StratAI's order beside the official rank, then the numbers behind each team. */
export function RankingsView({ data, eventKey, names, standings, over = false }: { data: EventAnalysisResponse; eventKey: string;
  names?: EventTeamsResponse | null; standings?: Standing[]; /** The event has ended: its captains are known, so none is "likely". */ over?: boolean }) {
  const ordering = data.ordering
  const fromScores = ordering.model === SCORE_RATING
  const ours = useOurTeam()
  const place = useMemo(() => new Map(ordering.teams.map((t) => [t.team_number, t])), [ordering.teams])
  const official = useMemo(() => new Map((standings ?? []).map((s) => [s.team_number, s])), [standings])
  const name = useMemo(() => new Map((names?.teams ?? []).map((t) => [t.team_number, t.name])), [names])
  const captains = new Set(over ? [] : data.captain_candidates.team_numbers)
  const measured = (id: string, title: string, of: (v: TeamStrengthView) => Measure, digits = 0): Column =>
    ({ id, name: title, of, digits, value: (v) => of(v).value })
  const all: Column[] = [
    measured('epa', 'EPA', (v) => v.epa.total, 1),
    measured('average', 'Avg score', (v) => v.scoring.average_score, 0),
    measured('consistency', 'Consistency', (v) => v.scoring.consistency_rating),
    measured('reliability', 'Reliability', (v) => v.scoring.reliability_score),
    measured('defense', 'Defense', (v) => v.defense.score, 1),
  ]
  const rows = data.team_comparison.teams
  // A column nobody has a number in is left out, and said once below.
  const present = all.filter((c) => rows.some((v) => c.value(v) !== null))
  // Reliability only helps when teams differ: once every match is played it is 100 for everyone.
  const allReliable = rows.every((v) => v.scoring.reliability_score.value === 100)
  const columns = present.filter((c) => !(c.id === 'reliability' && allReliable))
  const missing = all.filter((c) => !present.includes(c) && c.id !== 'defense')
  const [sort, setSort] = useState<{ id: string; down: boolean }>({ id: 'place', down: false })
  const scores = ordering.teams.flatMap((t) => (t.score === null ? [] : [t.score]))
  const [low, high] = [Math.min(...scores), Math.max(...scores)]
  const value = (v: TeamStrengthView): number | null => {
    const mine = place.get(v.team_number)
    if (sort.id === 'place') return mine && mine.score !== null ? mine.rank : null
    if (sort.id === 'official') return official.get(v.team_number)?.rank ?? null
    if (sort.id === 'team') return v.team_number
    return all.find((c) => c.id === sort.id)?.value(v) ?? null
  }
  const sorted = [...rows].sort((a, b) => {
    const [x, y] = [value(a), value(b)]
    if (x === null || y === null) return (x === null ? 1 : 0) - (y === null ? 1 : 0) || a.team_number - b.team_number // absent last, never as zero
    return (sort.down ? y - x : x - y) || a.team_number - b.team_number
  })
  const header = (id: string, title: string, down = true) => (
    <th scope="col" key={id} aria-sort={sort.id === id ? (sort.down ? 'descending' : 'ascending') : undefined} className="num">
      <button type="button" className="sort-button" onClick={() => setSort({ id, down: sort.id === id ? !sort.down : down })}>{title}
        <span aria-hidden="true">{sort.id === id ? (sort.down ? ' ↓' : ' ↑') : ''}</span></button></th>
  )
  return (
    <section className="card" aria-labelledby="ordering-heading">
      <div className="card-head"><h2 id="ordering-heading">Team rankings</h2>
        <span className="small muted">Tap a column to sort</span></div>
      {rows.length === 0 ? <p className="empty">No teams are listed for this event yet.</p> : (
        <div className="table-scroll">
          <table className="grid compact rankings">
            <caption className="visually-hidden">Team rankings, {rows.length} teams</caption>
            <thead><tr>
              {header('team', 'Team', false)}{header('place', 'StratAI order', false)}
              {official.size > 0 && header('official', 'Official rank', false)}
              {columns.map((c) => header(c.id, c.name))}
            </tr></thead>
            <tbody>
              {sorted.map((v) => {
                const mine = place.get(v.team_number)
                const now = official.get(v.team_number)
                return (
                  <tr key={v.team_number} className={ourRowClass(v.team_number, ours)}>
                    <th scope="row"><PageLink to={teamPath(eventKey, v.team_number)}>{v.team_number}</PageLink>
                      <OursMark team={v.team_number} ours={ours} />
                      {name.get(v.team_number) && <span className="team-name">{name.get(v.team_number)}</span>}</th>
                    <td className="num">{!mine || mine.score === null ? <span className="muted small" title={fromScores ? 'no match on record' : 'no EPA'}>not ranked</span> : (
                      <span className="place"><strong>{mine.rank}</strong>
                        <span className="strength-bar" aria-hidden="true"><span style={{ width: `${high > low ? Math.max(4, (100 * (mine.score - low)) / (high - low)) : 100}%` }} /></span>
                        {captains.has(v.team_number) && <span className="tag">likely captain</span>}</span>)}</td>
                    {official.size > 0 && <td className="num">{now ? <>{now.rank}{record(now) && <span className="muted small record"> · {record(now)}</span>}</> : <Absent />}</td>}
                    {columns.map((c) => <td key={c.id} className="num"><MeasureValue measure={c.of!(v)} digits={c.digits} bare hideReason /></td>)}
                  </tr>
                )
              })}
            </tbody>
          </table>
        </div>
      )}
      {missing.map((c) => <p key={c.id} className="small muted">{c.id === 'epa' ? '' : `${c.name}: `}{sentence(reasonText(sharedAbsence(rows.map(c.of!)) ?? 'insufficient_data'))}</p>)}
      <details className="small">
        <summary>What these numbers mean</summary>
        <dl className="facts">
          <dt>StratAI order</dt><dd>Teams from strongest to weakest, by {fromScores ? 'their alliances’ match scores'
            : ordering.model === 'raw_epa' ? 'EPA' : 'the trained ranking model'}, using results up to <When value={data.as_of} />.
            The bar shows how strong each team looks next to the best one here. {captains.size > 0 && ` The likely captains are the top ${captains.size}.`}</dd>
          {official.size > 0 && <><dt>Official rank</dt><dd>The qualification standings from The Blue Alliance, with wins, losses and ties.</dd></>}
          <dt>EPA</dt><dd>Points the robot usually adds to its alliance, from Statbotics. It comes from the last event the team finished.</dd>
          <dt>Avg score</dt><dd>The whole alliance&apos;s score, not one robot&apos;s.</dd>
          <dt>Consistency</dt><dd>0 to 100. Higher means scores change less from match to match.</dd>
          <dt>Reliability</dt><dd>0 to 100. The share of its scheduled matches that have a result; it does not count breakdowns.
            {allReliable && ' It is 100 for every team here, so it has no column.'}</dd>
          {columns.some((c) => c.id === 'defense') && <><dt>Defense</dt><dd>0 to 5, only from imported scouting.</dd></>}
        </dl>
        {!fromScores && ordering.switch_time && <p>EPA alone is used until <When value={ordering.switch_time} />, then the trained ranking model.</p>}
        <EpaSourceNote epa={data.epa} />
      </details>
    </section>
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
                  <td>{t.name ?? <Absent />}</td>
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

const dayOf = (iso: string) => new Date(iso).toLocaleDateString(undefined, { weekday: 'long', month: 'short', day: 'numeric' })
const timeOf = (iso: string) => new Date(iso).toLocaleTimeString(undefined, { hour: 'numeric', minute: '2-digit' })

function MatchesView({ data, asOf, forecast, scorecard }: { data: EventMatchesResponse; asOf: string | null;
  forecast: QualificationForecastResponse | null; scorecard: PredictionScorecard | null }) {
  const ours = useOurTeam()
  const plays = (m: ScheduledMatchOut) => ours !== null && (m.red_team_numbers.includes(ours) || m.blue_team_numbers.includes(ours))
  const [show, setShow] = useState('all')
  const levels = [...new Set(data.matches.map((m) => m.competition_level ?? 'unknown'))]
  const shown = data.matches.filter((m) => show === 'all' || (show === 'ours' ? plays(m) : show === 'upcoming' ? !m.result
    : (m.competition_level ?? 'unknown') === show))
  // Qualification chances come from the forecast, playoff ones from the scorecard: each is the chance before that match.
  const chances = useMemo(() => new Map((forecast?.matches ?? []).map((m) => [m.match_key, m.win_probability])), [forecast])
  const cards = useMemo(() => new Map((scorecard?.matches ?? []).map((m) => [m.match_key, m])), [scorecard])
  const chance = (m: ScheduledMatchOut) => {
    const served = chances.get(m.match_key)
    if (served) return <ChanceCell value={served} />
    const card = cards.get(m.match_key)
    if (card?.favorite && card.chance !== null) {
      const pRed = card.favorite === 'red' ? card.chance : 1 - card.chance
      return <Chance pRed={pRed} />
    }
    return card?.left_out === 'even' ? <span className="chance-cell">Even<FieldBar pRed={0.5} /></span> : <Absent />
  }
  const anyChance = chances.size > 0 || cards.size > 0
  const choices = [{ id: 'all', name: 'All matches' }, ...(data.matches.some(plays) ? [{ id: 'ours', name: 'Our matches' }] : []),
    ...(data.matches.some((m) => !m.result) && data.matches.some((m) => m.result) ? [{ id: 'upcoming', name: 'Not played yet' }] : []),
    ...(levels.length > 1 ? levels.map((l) => ({ id: l, name: `${levelName(l)}s` })) : [])]
  return (
    <section className="card" aria-labelledby="matches-heading">
      <div className="card-head">
        <h2 id="matches-heading">Matches ({shown.length})</h2>
        {choices.length > 1 && (
          <label className="inline">Show
            <select value={show} onChange={(e) => setShow(e.target.value)}>
              {choices.map((c) => <option key={c.id} value={c.id}>{c.name}</option>)}
            </select>
          </label>
        )}
      </div>
      {asOf && <p className="small muted">Showing results up to <When value={data.as_of} />. Later results are hidden, and so are playoff matches until alliance selection was done.</p>}
      {shown.length === 0 ? <p className="empty">No matches yet.</p> : (
        <div className="table-scroll stack-on-phone match-list">
          <table className="grid compact">
            <caption className="visually-hidden">Matches at {data.event_key}</caption>
            <thead><tr><th scope="col">Match</th><th scope="col">Red</th><th scope="col">Blue</th>
              <th scope="col">Score</th>{anyChance && <th scope="col">Chance before the match</th>}<th scope="col"><span className="visually-hidden">Report</span></th></tr></thead>
            <tbody>
              {shown.flatMap((m, i) => {
                const day = dayHeading(m)
                const starts = i === 0 || day !== dayHeading(shown[i - 1])
                return [
                  ...(starts ? [<tr key={`day-${m.match_key}`} className="day-row"><th scope="colgroup" colSpan={anyChance ? 6 : 5}>{day}</th></tr>] : []),
                  <tr key={m.match_key} className={plays(m) ? 'row-ours' : undefined}>
                    <th scope="row"><PageLink to={matchPath(m.match_key)}>{matchLabel(m)}</PageLink>
                      {m.scheduled_time && <time className="muted small match-time" dateTime={m.scheduled_time}>{timeOf(m.scheduled_time)}</time>}</th>
                    <td><AllianceTeams teams={m.red_team_numbers} eventKey={data.event_key} tone="red" /></td>
                    <td><AllianceTeams teams={m.blue_team_numbers} eventKey={data.event_key} tone="blue" /></td>
                    <td><ResultCell match={m} /></td>
                    {anyChance && <td>{chance(m)}</td>}
                    <td><PageLink hideWhenBlocked to={reportPath(m.match_key, asOf)} aria-label={`Pre-match report for ${matchLabel(m)}`}>Report</PageLink></td>
                  </tr>,
                ]
              })}
            </tbody>
          </table>
        </div>
      )}
    </section>
  )
}

const dayHeading = (m: { scheduled_time: string | null }) => (m.scheduled_time ? dayOf(m.scheduled_time) : 'No scheduled time')

function ForecastView({ data, standings }: { data: QualificationForecastResponse; standings: Standing[] }) {
  const won = new Map(standings.filter((s) => s.wins !== null && s.matches_played).map((s) => [s.team_number, s]))
  const ours = useOurTeam()
  const most = Math.max(1, ...data.teams.map((t) => t.qualification_matches))
  const teams = [...data.teams].sort((a, b) => b.expected_wins - a.expected_wins || a.team_number - b.team_number)
  return (
    <section className="card" aria-labelledby="records-heading">
      <h2 id="records-heading">Expected qualification wins</h2>
      <p className="small muted">Each match&apos;s win chance, taken just before it was played, added up. The band is the range most teams should land in.</p>
      {data.low_confidence && <p className="notice notice-warn">Less certain: it is early, and some teams here have played fewer than 3 matches this season.</p>}
      {teams.length === 0 ? <p className="empty">No qualification schedule yet.</p> : (
        <div className="table-scroll">
          <table className="grid compact forecast">
            <caption className="visually-hidden">Expected wins per team</caption>
            <thead><tr><th scope="col">Team</th><th scope="col" className="num">Expected wins</th><th scope="col">Likely range</th>{won.size > 0 && <th scope="col" className="num">Won so far</th>}</tr></thead>
            <tbody>
              {teams.map((t) => (
                <tr key={t.team_number} className={ourRowClass(t.team_number, ours)}>
                  <th scope="row"><PageLink to={teamPath(data.event_key, t.team_number)}>{t.team_number}</PageLink>
                    <OursMark team={t.team_number} ours={ours} /></th>
                  <td className="num"><strong>{formatNumber(t.expected_wins, 1)}</strong> <span className="muted small of-total">of {t.qualification_matches}</span></td>
                  <td><span className="range"><span className="range-track" aria-hidden="true">
                    <span className="range-band" style={{ left: `${(100 * t.range80_low) / most}%`, width: `${Math.max(2, (100 * (t.range80_high - t.range80_low)) / most)}%` }} />
                    <span className="range-mark" style={{ left: `${(100 * t.expected_wins) / most}%` }} /></span>
                    <span className="nowrap">{t.range80_low}–{t.range80_high}</span></span></td>
                  {won.size > 0 && <td className="num">{won.has(t.team_number) ? <>{won.get(t.team_number)!.wins} <span className="muted small nowrap">in {won.get(t.team_number)!.matches_played}</span></> : <Absent />}</td>}
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
    </section>
  )
}
