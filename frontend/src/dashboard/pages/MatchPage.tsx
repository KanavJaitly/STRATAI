import { useState } from 'react'
import { Link, useParams, useSearchParams } from 'react-router-dom'

import { dashboardApi, type Side } from '../../api/dashboard'
import type { WinProbabilityResponse } from '../../api/generated'
import { useAuth } from '../../auth/authState'
import { DataFreshness } from '../../components/DataFreshness'
import { useResource } from '../../components/useResource'
import { RecordObservation, SaveCoachStrategy } from '../coachInputs'
import { AllianceTeams, PageHeader } from '../common'
import { CalibratedProbabilityView, EpaSourceNote, ResourceView, When } from '../display'
import { epaText, reasonText, SCORE_RATING } from '../labels'
import { useEventName } from '../../workspace/events'
import { StrategyWorkbench } from '../strategy'
import { ResultCell } from '../common'
import { RoleIdeas } from '../../workspace/RoleIdeas'
import { MatchNotebook } from '../../workspace/TeamNotebook'
import { eventOfMatch, matchLabel, reportPath, seasonOf } from '../routing'

/** P8-M4: the match strategy view for one scheduled match, plus its M6/M7 win probability (a separate model). */
export function MatchPage() {
  const matchKey = useParams().matchKey ?? ''
  const eventKey = eventOfMatch(matchKey)
  const [params, setParams] = useSearchParams()
  const side: Side = params.get('side') === 'blue' ? 'blue' : 'red'
  const matches = useResource((s) => dashboardApi.eventMatches(eventKey, null, s), `matches:${eventKey}:now`)
  const match = matches.data?.matches.find((m) => m.match_key === matchKey) ?? null
  const recommendation = useResource((s) => dashboardApi.matchRecommend(matchKey, { side }, s), `recommend:${matchKey}:${side}`)
  const winProbability = useResource((s) => dashboardApi.matchWinProbability(matchKey, s), `winprob:${matchKey}`)

  const red = recommendation.data?.context.red_team_numbers ?? match?.red_team_numbers ?? []
  const blue = recommendation.data?.context.blue_team_numbers ?? match?.blue_team_numbers ?? []
  const ours = side === 'red' ? red : blue
  const theirs = side === 'red' ? blue : red
  const season = seasonOf(eventKey)
  const eventName = useEventName(eventKey)
  // The strategy workbench and coach inputs are the strategy tools; a role with only the read-only match plan (the
  // Drive team) sees the plan on the Drive team page instead. Signed out (open access, a page on its own): as before.
  const { signedIn, can } = useAuth()
  const tools = !signedIn || can('strategy_tools')
  const setSide = (next: Side) => {
    const nextParams = new URLSearchParams(params)
    nextParams.set('side', next)
    setParams(nextParams)
  }

  // New results update the numbers by themselves, but never a strategy someone is comparing: that waits for a tap. A match
  // already played keeps its pre-match prediction and plan.
  const [planOutdated, setPlanOutdated] = useState(false)
  const [news, setNews] = useState(0) // counts the times new results arrived
  const update = () => {
    matches.refresh()
    if (match?.result) return
    setNews((n) => n + 1)
    winProbability.refresh()
    if (tools) setPlanOutdated(true)
  }

  return (
    <>
      <PageHeader title={match ? `${matchLabel(match)} · ${eventName}` : matchKey}
        crumbs={[{ to: season ? `/?season=${season}` : '/', label: season ? `${season} events` : 'Events' },
          { to: `/events/${encodeURIComponent(eventKey)}?tab=matches`, label: eventName }]}
        subtitle={match ? <>Scheduled <When value={match.scheduled_time} /> · result: <ResultCell match={match} /></> : undefined}
        actions={<Link className="button-link" to={reportPath(matchKey)}>Pre-match report</Link>} />
      <DataFreshness eventKey={eventKey} onChanged={update} />
      {matches.error != null && !match && <ResourceView resource={matches} what="match list">{() => null}</ResourceView>}
      {(red.length > 0 || blue.length > 0) && (
        <p className="alliances-line"><AllianceTeams teams={red} eventKey={eventKey} tone="red" />{' '}
          <span className="muted">vs</span>{' '}<AllianceTeams teams={blue} eventKey={eventKey} tone="blue" /></p>
      )}
      <section className="card" aria-labelledby="winprob-heading">
        <h2 id="winprob-heading">Chance to win</h2>
        <p className="small muted">Worked out from how both alliances have played so far, without looking at strategy. The strategy
          odds further down are worked out separately, so the two can differ.</p>
        <ResourceView resource={winProbability} what="win probability">
          {(data) => <WinProbabilityView data={data} />}
        </ResourceView>
      </section>
      <MatchNotebook eventKey={eventKey} red={red} blue={blue} />
      {tools && (
        <fieldset className="side-choice">
          <legend>Plan for</legend>
          {(['red', 'blue'] as Side[]).map((s) => (
            <label key={s} className="inline">
              <input type="radio" name="side" value={s} checked={side === s} onChange={() => setSide(s)} />
              {s === 'red' ? 'Red alliance' : 'Blue alliance'}
            </label>
          ))}
        </fieldset>
      )}
      {tools && signedIn && ours.length === 3 && <RoleIdeas matchKey={matchKey} side={side} news={news} />}
      {tools && planOutdated && (
        <p className="notice notice-info" role="status">New results have come in since this plan was made.{' '}
          <button type="button" className="secondary" onClick={() => { setPlanOutdated(false); recommendation.refresh() }}>
            Update the plan</button></p>
      )}
      {!tools ? null : ours.length === 3 || recommendation.loading || recommendation.error
        ? <StrategyWorkbench key={`${side}:${ours.join(',')}`} side={side} recommendation={recommendation} ours={ours} theirs={theirs}
            ops={{ compare: (body, signal) => dashboardApi.matchCompare(matchKey, body, signal) }}
            coachActions={(coach, valid) => ours.length === 3
              ? <SaveCoachStrategy eventKey={eventKey} matchKey={matchKey} strategy={coach} valid={valid} /> : null} />
        : matches.loading ? <p className="loading" role="status">Loading the match…</p>
          : <p className="notice notice-warn">This match does not have three teams on each alliance yet, so there is no plan to show.</p>}
      {tools && red.length + blue.length > 0 && (
        <section className="card" aria-labelledby="coach-heading">
          <h2 id="coach-heading">Coach inputs</h2>
          <RecordObservation eventKey={eventKey} teams={[...red, ...blue]} />
        </section>
      )}
    </>
  )
}

export function WinProbabilityView({ data }: { data: WinProbabilityResponse }) {
  return (
    <>
      <CalibratedProbabilityView value={data.win_probability} />
      <p className="small">For a {data.probability_scope} match, using results up to <When value={data.as_of} />.</p>
      {data.warning && <p className="notice notice-warn">{data.warning}</p>}
      <p className="small muted">{data.evidence}</p>
      {data.model_type === SCORE_RATING ? <p className="small muted">It uses match scores only, not EPA.</p> : <>
      <details>
        <summary>Where each team's EPA comes from</summary>
        <div className="table-scroll">
        <table className="grid compact">
          <thead><tr><th scope="col">Team</th><th scope="col">Alliance</th><th scope="col">EPA from</th><th scope="col">Up to date?</th></tr></thead>
          <tbody>
            {data.teams.map((t) => (
              <tr key={t.team_number}>
                <th scope="row">{t.team_number}</th><td>{t.alliance ?? '—'}</td>
                <td>{t.epa_value_source ? epaText(t.epa_value_source) : '—'}{t.epa_source_event_key ? ` · ${t.epa_source_event_key}` : ''}</td>
                <td>{t.epa_source_state ? epaText(t.epa_source_state) : t.epa_withheld_reason ? reasonText(t.epa_withheld_reason) : '—'}</td>
              </tr>
            ))}
          </tbody>
        </table>
        </div>
      </details>
      <EpaSourceNote epa={data.epa} />
      </>}
    </>
  )
}
