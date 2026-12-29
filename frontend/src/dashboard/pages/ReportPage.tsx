import { useEffect, useLayoutEffect, useState } from 'react'
import { Link, useParams, useSearchParams } from 'react-router-dom'

import { dashboardApi, type Side } from '../../api/dashboard'
import type { AssessmentOut, PreMatchReportResponse, PreMatchTeam, RobotPlan, StrategySide } from '../../api/generated'
import { DataFreshness } from '../../components/DataFreshness'
import { useResource } from '../../components/useResource'
import { AllianceTeams } from '../common'
import { Absent, CalibratedProbabilityView, EpaSourceNote, MeasureValue, OddsView, ResourceView, ValidationBadge, When } from '../display'
import { BriefingPanel } from '../briefing'
import { StrategyTable } from '../strategy'
import { SynergyView } from '../synergy'
import { StrengthView } from './TeamPage'
import { useAsOf } from '../asOfParams'
import { comparisonText, reasonText, selectionText, strategyUnavailable } from '../labels'
import { useEventName } from '../../workspace/events'
import { eventOfMatch, matchPath } from '../routing'

/**
 * P8-M6: the shareable pre-match report (GET /matches/{m}/pre-match-report). Everything comes from that one response,
 * taken at one moment. The items no engine produces are named in one line at the end (P7-Q12, P8-Q6): nothing is
 * derived, guessed or written here. The URL (match, `as_of`, our alliance) reproduces the report exactly.
 */
export function ReportPage() {
  const matchKey = useParams().matchKey ?? ''
  const [asOf] = useAsOf()
  const [params, setParams] = useSearchParams()
  const ours: Side = params.get('side') === 'blue' ? 'blue' : 'red'
  const report = useResource((s) => dashboardApi.preMatchReport(matchKey, asOf, s), `report:${matchKey}:${asOf}`)
  useEffect(() => { document.title = `Pre-match report · ${matchKey} · STRATAI` }, [matchKey])
  const setOurs = (side: Side) => { const next = new URLSearchParams(params); next.set('side', side); setParams(next) }
  return (
    <article className="report">
      <DataFreshness eventKey={eventOfMatch(matchKey)} />
      <ResourceView resource={report} what="Pre-match report" loadingText="Putting the pre-match report together (a few seconds)…">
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

/** "Qual 12" from a match key and its level; playoff keys (sf3m1) read "Semifinal 3-1"; anything else stays as it is. */
function matchName(matchKey: string, level: string | null): string {
  const part = matchKey.split('_')[1] ?? matchKey
  const qual = /^qm(\d+)$/.exec(part)
  const playoff = /^[a-z]+(\d+)m(\d+)$/.exec(part)
  if (qual) return `Qual ${qual[1]}`
  return playoff && level ? `${level.charAt(0).toUpperCase()}${level.slice(1)} ${playoff[1]}-${playoff[2]}` : part
}

function roleOf(robot: RobotPlan | undefined): string {
  if (!robot) return ''
  const role = robot.role ?? 'scoring'
  if (role === 'defense') return `Defense on ${robot.defense_target}`
  if (role === 'feeding') return `Feeding ${robot.feed_target}`
  return `Scoring (${(robot.components ?? ['auto', 'teleop', 'endgame']).join(', ') || 'nothing'})`
}

function AllianceSection({ data, side, title }: { data: PreMatchReportResponse; side: Side; title: string }) {
  const teams = data.teams.filter((t) => t.alliance === side)
  const strategySide = data.strategy.sides.find((s) => s.side === side)
  const { plan, label } = planFor(strategySide)
  const synergy = data.synergy.find((s) => s.alliance === side)
  // When every EPA cell is absent for one reason, the reason is stated once instead of in each cell.
  const epaCells = teams.flatMap((t) => [t.strength.epa.total, t.strength.epa.auto, t.strength.epa.teleop, t.strength.epa.endgame])
  const sharedEpaReason = epaCells.length > 0 && epaCells.every((m) => m.value === null
    && m.absent_reason === epaCells[0].absent_reason) ? epaCells[0].absent_reason : null
  const hide = sharedEpaReason !== null
  const season = data.event_key.slice(0, 4)
  const lastGame = teams.filter((t) => (t.strength.epa.source_event_key ?? season).slice(0, 4) !== season)
  return (
    <section className={`card report-alliance alliance-border-${side}`} aria-labelledby={`report-${side}`}>
      <h2 id={`report-${side}`}>{title} <AllianceTeams teams={teams.map((t) => t.team_number)} eventKey={data.event_key} tone={side} /></h2>
      <div className="table-scroll">
        <table className="grid compact">
          <caption className="visually-hidden">{title}: what each robot does and the points it usually adds</caption>
          <thead><tr><th scope="col">Robot</th><th scope="col">Job{label ? ` (${label})` : ''}</th>
            <th scope="col">EPA total</th><th scope="col">Auto</th><th scope="col">Teleop</th><th scope="col">Endgame</th></tr></thead>
          <tbody>
            {teams.map((t: PreMatchTeam) => (
              <tr key={t.team_number}>
                <th scope="row">{t.team_number}</th>
                <td>{plan ? roleOf(plan.strategy.robots.find((r) => r.team_number === t.team_number)) : <Absent />}</td>
                <td><MeasureValue measure={t.strength.epa.total} hideReason={hide} /></td>
                <td><MeasureValue measure={t.strength.epa.auto} hideReason={hide} /></td>
                <td><MeasureValue measure={t.strength.epa.teleop} hideReason={hide} /></td>
                <td><MeasureValue measure={t.strength.epa.endgame} hideReason={hide} /></td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
      {sharedEpaReason && <p className="small">No EPA for these robots: <Absent reason={sharedEpaReason} /></p>}
      {lastGame.length > 0 && <p className="small">EPA for {lastGame.map((t) => `${t.team_number} (${t.strength.epa.source_event_key})`).join(', ')} is
        from an earlier season’s game, so its auto, teleop and endgame points do not describe this game.</p>}
      {!plan && <p className="small">No jobs: <Absent reason={data.strategy.absent_code ?? 'no strategy'} /></p>}
      <p className="small muted">EPA is how many points each robot usually adds, in total and in each part of the match. The jobs
        come from the AI strategy tool.</p>
      {plan && strategySide && <p className="small">Odds for this alliance with the {label}: <OddsView odds={plan.odds} /></p>}
      {!plan && strategySide && strategySide.unavailable_reasons.length > 0 && (
        <p className="small muted">No strategy odds: {strategyUnavailable(strategySide.unavailable_reasons).join(' ')}</p>
      )}
      <h3>How well they fit together</h3>
      {synergy?.score ? <SynergyView data={synergy.score} status={synergy.validation.status} />
        : <AbsentPart code={synergy?.absent_code ?? null} reason={synergy?.absent_reason ?? null} />}
    </section>
  )
}

function Report({ data, ours, setOurs, asOf }: { data: PreMatchReportResponse; ours: Side; setOurs: (s: Side) => void;
  asOf: string | null }) {
  const theirs: Side = ours === 'red' ? 'blue' : 'red'
  const eventKey = data.event_key ?? eventOfMatch(data.match_key)
  const win = data.win_probability
  const eventName = useEventName(eventKey)
  useOpenDetailsForPrint()
  return (
    <>
      <header className="report-header">
        <p className="small muted no-print"><Link to={`/events/${encodeURIComponent(eventKey)}`}>{eventName}</Link> ·{' '}
          <Link to={matchPath(data.match_key)}>match page</Link></p>
        <h1>Pre-match report · {matchName(data.match_key, data.competition_level)}</h1>
        <p>Scheduled <When value={data.scheduled_time} /> · {data.competition_level ?? 'kind of match not known'} · using results up to <When value={data.as_of} />{' '}
          ({data.as_of_source === 'scheduled_time' ? 'when the match was due to start' : data.as_of_source === 'requested' ? 'the time you chose' : 'now, because the match is still ahead'})</p>
        <p><AllianceTeams teams={data.red_team_numbers} eventKey={eventKey} tone="red" /> <span className="muted">vs</span>{' '}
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
      <AllianceSection data={data} side={ours} title="Our alliance" />
      <AllianceSection data={data} side={theirs} title="The other alliance" />
      <section className="card" aria-labelledby="forecast-heading">
        <h2 id="forecast-heading">Chance to win</h2>
        {win.value ? <CalibratedProbabilityView value={win.value} /> : <AbsentPart code={win.absent_code} reason={win.absent_reason} />}
        <p className="small muted">For a {win.probability_scope} match. The strategy odds are worked out separately, so the two can differ.</p>
      </section>
      <section className="card" aria-labelledby="strategy-heading">
        <h2 id="strategy-heading">Plan for each alliance</h2>
        {data.strategy.absent_code ? <AbsentPart code={data.strategy.absent_code} reason={data.strategy.absent_reason} /> : (
          data.strategy.sides.map((s) => {
            const { plan, label } = planFor(s)
            return (
              <div key={s.side}>
                <h3>{s.side === 'red' ? 'Red' : 'Blue'}: {label || 'no plan'}</h3>
                {plan && <StrategyTable strategy={plan.strategy} caption={`${s.side} plan`} />}
                {s.recommended && <p className="small muted">{selectionText(s.candidates_evaluated)}{s.vs_baseline_label && ` Compared with the basic plan: ${comparisonText(s.vs_baseline_label)}.`}</p>}
              </div>
            )
          })
        )}
      </section>
      <section className="card" aria-labelledby="evidence-heading">
        <h2 id="evidence-heading">More about each robot</h2>
        <p className="small muted">Tap a team for its scoring, defense and feeding, using only what was known before the match.</p>
        {data.teams.map((t) => (
          <details key={t.team_number}>
            <summary>Team {t.team_number} ({t.alliance}) <ValidationBadge validation={t.validation} compact
              interactive={false} /></summary>
            <StrengthView view={t.strength} compact level={3} />
          </details>
        ))}
      </section>
      <BriefingPanel matchKey={data.match_key} asOf={asOf} reportAsOf={data.as_of} />
      <footer className="report-footer small muted">
        <EpaSourceNote epa={data.epa} />
        <p>Everything here comes from StratAI&apos;s own numbers. No AI chatbot wrote any of it. If one arranges the
          plain-sentence version, that version says so.</p>
        <p>Not covered, because StratAI has no way to work them out yet: {Object.keys(data.not_produced)
          .map((name) => name.replaceAll('_', ' ')).join(', ')}.</p>
      </footer>
    </>
  )
}
