import { useEffect, useLayoutEffect, useState } from 'react'
import { Link, useParams, useSearchParams } from 'react-router-dom'

import { dashboardApi, type Side } from '../../api/dashboard'
import type { AssessmentOut, PreMatchReportResponse, PreMatchTeam, RobotPlan, StrategySide } from '../../api/generated'
import { DataFreshness } from '../../components/DataFreshness'
import { useResource } from '../../components/useResource'
import { AllianceTeams, PageHeader } from '../common'
import { Absent, CalibratedProbabilityView, EpaSourceNote, MeasureValue, OddsView, ResourceView, When } from '../display'
import { BriefingPanel } from '../briefing'
import { PredictionNote } from '../PredictionNote'
import { SynergyView } from '../synergy'
import { StrengthView } from './TeamPage'
import { useAsOf } from '../asOfParams'
import { reasonText, selectionText, sentence, sharedAbsence, strategyUnavailable } from '../labels'
import { useEventName } from '../../workspace/events'
import { MatchKeys, SavedPlan } from '../../workspace/MatchBrief'
import { RoleIdeas } from '../../workspace/RoleIdeas'
import { useOurTeam } from '../../team/ours'
import { eventOfMatch, matchNameFromKey, matchPath } from '../routing'

/**
 * P8-M6: the shareable pre-match report (GET /matches/{m}/pre-match-report). Everything comes from that one response,
 * taken at one moment, except the parts that come from our own scouting and plans (MatchBrief). The items no engine produces are named at the end (P7-Q12, P8-Q6): nothing is
 * derived, guessed or written here. The URL (match, `as_of`, our alliance) reproduces the report exactly.
 */
export function ReportPage() {
  const matchKey = useParams().matchKey ?? ''
  const [asOf] = useAsOf()
  const [params, setParams] = useSearchParams()
  const ourTeam = useOurTeam()
  const asked = params.get('side')
  const report = useResource((s) => dashboardApi.preMatchReport(matchKey, asOf, s), `report:${matchKey}:${asOf}`)
  // The side named in the address, else our own team's side, else red.
  const ours: Side = asked === 'blue' || asked === 'red' ? asked
    : ourTeam !== null && report.data?.blue_team_numbers.includes(ourTeam) ? 'blue' : 'red'
  const setOurs = (side: Side) => { const next = new URLSearchParams(params); next.set('side', side); setParams(next) }
  return (
    <article className="report">
      <DataFreshness eventKey={eventOfMatch(matchKey)} />
      {!report.data && <PageHeader title={`Pre-match report · ${matchNameFromKey(matchKey)}`} />}
      <ResourceView resource={report} what="Pre-match report" loadingText="Putting the pre-match report together (this can take up to a minute)…">
        {(data) => <Report data={data} ours={ours} setOurs={setOurs} asOf={asOf} />}
      </ResourceView>
    </article>
  )
}

function ShareBar() {
  const [copied, setCopied] = useState<'idle' | 'ok' | 'failed'>('idle')
  const url = window.location.href
  const copy = async () => {
    try {
      await navigator.clipboard.writeText(url)
      setCopied('ok')
    } catch {
      setCopied('failed')
    }
  }
  return (
    <div className="share-bar no-print">
      <button type="button" className="secondary" onClick={() => void copy()}>Copy link</button>
      <button type="button" className="secondary" onClick={() => window.print()}>Print</button>
      <span role="status" className="small muted">
        {copied === 'ok' ? 'Link copied.' : copied === 'failed' ? <>Copy this link: <code>{url}</code></> : 'The link opens this same report.'}
      </span>
    </div>
  )
}

function AbsentPart({ code, reason }: { code: string | null; reason: string | null }) {
  return <p className="notice notice-info absent-part"><strong>Not available</strong>{code && <> ({reasonText(code)})</>}{reason ? `: ${reason}` : ''}</p>
}

/** Printing shows every collapsed section: each closed <details> in the report opens for the print and closes after. */
// A layout effect: the listener is attached during the commit that renders the report, so there is no moment when
// the report is on screen but printing would not open its sections. Repeated beforeprint events add to the list
// rather than replacing it, so afterprint always restores every section it opened.
function useOpenDetailsForPrint() {
  useLayoutEffect(() => {
    let opened: HTMLDetailsElement[] = []
    const before = () => {
      const closed = [...document.querySelectorAll<HTMLDetailsElement>('.report details:not([open])')]
      closed.forEach((d) => { d.open = true })
      opened = [...opened, ...closed]
    }
    const after = () => { opened.forEach((d) => { d.open = false }); opened = [] }
    window.addEventListener('beforeprint', before)
    window.addEventListener('afterprint', after)
    return () => { window.removeEventListener('beforeprint', before); window.removeEventListener('afterprint', after) }
  }, [])
}

/** The strategy the report shows for one side: the engine's recommendation, else its baseline. */
function planFor(side: StrategySide | undefined): { plan: AssessmentOut | null; label: string } {
  if (side?.recommended) return { plan: side.recommended, label: 'AI recommendation' }
  if (side?.baseline) return { plan: side.baseline, label: 'basic plan' }
  return { plan: null, label: '' }
}

function roleOf(robot: RobotPlan | undefined): string {
  if (!robot) return ''
  const role = robot.role ?? 'scoring'
  if (role === 'defense') return `Defense on ${robot.defense_target}`
  if (role === 'feeding') return `Feeding ${robot.feed_target}`
  return `Scoring (${(robot.components ?? ['auto', 'teleop', 'endgame']).join(', ') || 'nothing'})`
}

const EPA_PARTS = [{ key: 'total', name: 'EPA' }, { key: 'auto', name: 'Auto' }, { key: 'teleop', name: 'Teleop' },
  { key: 'endgame', name: 'Endgame' }] as const

/** When every EPA cell of these robots is absent for one reason: that reason, stated once instead of in each cell. */
function epaAbsence(teams: PreMatchTeam[]): string | null {
  return sharedAbsence(teams.flatMap((t) => EPA_PARTS.map((part) => t.strength.epa[part.key])))
}

/** Why neither alliance has a plan or robot points to show: one note instead of two cards of absences. Null when either has. */
function nothingToCompare(data: PreMatchReportResponse): string[] | null {
  const reason = epaAbsence(data.teams)
  if (reason === null || data.strategy.sides.some((s) => s.recommended)) return null
  const reasons = data.strategy.sides.flatMap((s) => s.unavailable_reasons).filter((r) => !/^missing_input:\d+:(?!score_scale)/.test(r))
  return [...new Set([sentence(reasonText(reason)), ...strategyUnavailable(reasons)])]
}

function AllianceSection({ data, side, title }: { data: PreMatchReportResponse; side: Side; title: string }) {
  const teams = data.teams.filter((t) => t.alliance === side)
  const strategySide = data.strategy.sides.find((s) => s.side === side)
  const { plan, label } = planFor(strategySide)
  const synergy = data.synergy.find((s) => s.alliance === side)
  const sharedEpaReason = epaAbsence(teams)
  const hide = sharedEpaReason !== null
  const season = data.event_key.slice(0, 4)
  // The basic plan (every robot scores in every part) says nothing about a job, so only a recommendation is shown.
  const jobs = strategySide?.recommended ? plan : null
  const lastGame = teams.filter((t) => (t.strength.epa.source_event_key ?? season).slice(0, 4) !== season)
  return (
    <section className={`card report-alliance alliance-border-${side}`} aria-labelledby={`report-${side}`}>
      <h2 id={`report-${side}`}>{title} <AllianceTeams teams={teams.map((t) => t.team_number)} eventKey={data.event_key} tone={side} /></h2>
      {(jobs || !hide) && <div className="table-scroll">
        <table className="grid compact">
          <caption className="visually-hidden">{title}: what each robot does and the points it usually adds</caption>
          <thead><tr><th scope="col">Robot</th>{jobs && <th scope="col">Job ({label})</th>}
            {!hide && EPA_PARTS.map((part) => <th scope="col" className="num" key={part.key}>{part.name}</th>)}</tr></thead>
          <tbody>
            {teams.map((t: PreMatchTeam) => (
              <tr key={t.team_number}>
                <th scope="row">{t.team_number}</th>
                {jobs && <td>{roleOf(jobs.strategy.robots.find((r) => r.team_number === t.team_number))}</td>}
                {!hide && EPA_PARTS.map((part) => <td className="num" key={part.key}><MeasureValue measure={t.strength.epa[part.key]} bare /></td>)}
              </tr>
            ))}
          </tbody>
        </table>
      </div>}
      {!hide && <p className="small muted">EPA is how many points a robot usually adds to its alliance.</p>}
      {sharedEpaReason && <p className="small muted">{sentence(reasonText(sharedEpaReason))}</p>}
      {!hide && lastGame.length > 0 && <p className="small">EPA for {lastGame.map((t) => `${t.team_number} (${t.strength.epa.source_event_key})`).join(', ')} is
        from an earlier season’s game, so its auto, teleop and endgame points do not describe this game.</p>}
      {jobs && plan && <p className="small">Odds for this alliance with the {label}: <OddsView odds={plan.odds} />
        {strategySide?.recommended && <span className="muted"> · {selectionText(strategySide.candidates_evaluated)}</span>}</p>}
      {!jobs && strategySide && strategySide.unavailable_reasons.length > 0 && (
        <p className="small muted">No strategy odds. {strategyUnavailable(strategySide.unavailable_reasons).join(' ')}</p>
      )}
      {!plan && data.strategy.absent_code && <p className="small muted">No jobs: <Absent reason={data.strategy.absent_code} /></p>}
      <details className="small"><summary>How well they fit together</summary>
      {synergy?.score ? <SynergyView data={synergy.score} status={synergy.validation.status} />
        : <AbsentPart code={synergy?.absent_code ?? null} reason={synergy?.absent_reason ?? null} />}</details>
    </section>
  )
}

function Report({ data, ours, setOurs, asOf }: { data: PreMatchReportResponse; ours: Side; setOurs: (s: Side) => void;
  asOf: string | null }) {
  const theirs: Side = ours === 'red' ? 'blue' : 'red'
  const eventKey = data.event_key ?? eventOfMatch(data.match_key)
  const win = data.win_probability
  const eventName = useEventName(eventKey)
  const name = matchNameFromKey(data.match_key)
  const ourTeam = useOurTeam()
  const mine = ourTeam === null ? null : data.red_team_numbers.includes(ourTeam) ? 'red' : data.blue_team_numbers.includes(ourTeam) ? 'blue' : null
  const full = data.red_team_numbers.length === 3 && data.blue_team_numbers.length === 3
  useEffect(() => { document.title = `Pre-match report · ${name} · STRATAI` }, [name])
  useOpenDetailsForPrint()
  const nothing = nothingToCompare(data)
  return (
    <>
      <header className="report-header">
        <p className="small muted no-print"><Link to={`/events/${encodeURIComponent(eventKey)}`}>{eventName}</Link> ·{' '}
          <Link to={matchPath(data.match_key)}>match page</Link></p>
        <h1>Pre-match report · {name}</h1>
        <p className="muted">{eventName} · <When value={data.scheduled_time} /> · using results up to{' '}
          {data.as_of_source === 'scheduled_time' ? 'the start of the match' : <When value={data.as_of} />}</p>
        <p className="alliances-line"><AllianceTeams teams={data.red_team_numbers} eventKey={eventKey} tone="red" /> <span className="muted">vs</span>{' '}
          <AllianceTeams teams={data.blue_team_numbers} eventKey={eventKey} tone="blue" /></p>
        <fieldset className="side-choice no-print">
          <legend>Our alliance</legend>
          {(['red', 'blue'] as Side[]).map((s) => (
            <label key={s} className="inline">
              <input type="radio" name="ours" value={s} checked={ours === s} onChange={() => setOurs(s)}
                aria-label={`Our alliance: ${s === 'red' ? 'Red' : 'Blue'}`} />
              {s === 'red' ? 'Red' : 'Blue'}
            </label>
          ))}
        </fieldset>
        <ShareBar />
      </header>
      <section className="card" aria-labelledby="forecast-heading">
        <h2 id="forecast-heading">Chance to win</h2>
        {win.value ? <CalibratedProbabilityView value={win.value} ours={mine} /> : <AbsentPart code={win.absent_code} reason={win.absent_reason} />}
      </section>
      <PredictionNote model={win.value?.model.model_type} />
      {full && <MatchKeys match={{ matchKey: data.match_key, eventKey, red: data.red_team_numbers, blue: data.blue_team_numbers, side: ours, asOf: data.as_of }} />}
      {/* Ideas and the saved plan are the current ones, so a report for a chosen earlier moment leaves them out. */}
      {full && !asOf && <SavedPlan matchKey={data.match_key} side={ours} />}
      {full && !asOf && <RoleIdeas matchKey={data.match_key} side={ours} played={data.as_of_source === 'scheduled_time'} />}
      {nothing ? (
        <section className="card" aria-labelledby="plans-heading">
          <h2 id="plans-heading">AI plan and robot points</h2>
          <p className="muted">Not available for this match yet. {nothing.join(' ')}</p>
          {data.synergy.filter((s) => s.score).map((s) => (
            <details key={s.alliance} className="small"><summary>How well the {s.alliance} alliance fits together</summary>
              <SynergyView data={s.score!} status={s.validation.status} /></details>))}
        </section>
      ) : <>
        <AllianceSection data={data} side={ours} title="Our alliance" />
        <AllianceSection data={data} side={theirs} title="The other alliance" />
      </>}
      <section className="card" aria-labelledby="evidence-heading">
        <h2 id="evidence-heading">More about each robot</h2>
        <p className="small muted no-print">Tap a team for its scoring at this event, using only what was known before the match.</p>
        {data.teams.map((t) => (
          <details key={t.team_number}>
            <summary>Team {t.team_number} <span className={`score-${t.alliance}`}>({t.alliance})</span></summary>
            <StrengthView view={t.strength} compact level={3} />
          </details>
        ))}
      </section>
      <BriefingPanel matchKey={data.match_key} asOf={asOf} reportAsOf={data.as_of} />
      <footer className="report-footer small muted">
        <p>Every number here is StratAI&apos;s own; no AI chatbot wrote any of it.</p>
        <details className="no-print-fold"><summary>What this report leaves out</summary>
          <EpaSourceNote epa={data.epa} />
          <p>Not covered, because StratAI has no way to work them out yet: {Object.keys(data.not_produced)
            .map((n) => n.replaceAll('_', ' ')).join(', ')}.</p></details>
      </footer>
    </>
  )
}
