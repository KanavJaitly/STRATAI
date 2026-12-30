import { useState } from 'react'
import { useParams, useSearchParams } from 'react-router-dom'

import { dashboardApi, type Side } from '../../api/dashboard'
import type { WinProbabilityResponse } from '../../api/generated'
import { useAuth } from '../../auth/authState'
import { PageLink } from '../../auth/guards'
import { DataFreshness } from '../../components/DataFreshness'
import { useResource } from '../../components/useResource'
import { useOurTeam } from '../../team/ours'
import { useEventName } from '../../workspace/events'
import { MatchBrief } from '../../workspace/MatchBrief'
import { RecordObservation, SaveCoachStrategy } from '../coachInputs'
import { AllianceTeams, PageHeader, ResultCell } from '../common'
import { CalibratedProbabilityView, EpaSourceNote, ResourceView, When } from '../display'
import { Fold } from '../Fold'
import { epaText, reasonText, SCORE_RATING } from '../labels'
import { PredictionNote } from '../PredictionNote'
import { ReplayLink } from '../ReplayLink'
import { useReplays } from '../replays'
import { eventOfMatch, matchLabel, matchNameFromKey, reportPath, seasonOf } from '../routing'
import { StrategyWorkbench } from '../strategy'

/** One match as a one-page brief (P8-M4, redesigned 2026-12-30): the chance to win, then who to stop, what each robot is good
 * at, our plan and our scouts' notes. Comparing plans and reporting a robot problem are folded away below. */
export function MatchPage() {
  const matchKey = useParams().matchKey ?? ''
  const eventKey = eventOfMatch(matchKey)
  const [params, setParams] = useSearchParams()
  const matches = useResource((s) => dashboardApi.eventMatches(eventKey, null, s), `matches:${eventKey}:now`)
  const match = matches.data?.matches.find((m) => m.match_key === matchKey) ?? null
  const winProbability = useResource((s) => dashboardApi.matchWinProbability(matchKey, s), `winprob:${matchKey}`)
  const red = match?.red_team_numbers ?? winProbability.data?.red_team_numbers ?? []
  const blue = match?.blue_team_numbers ?? winProbability.data?.blue_team_numbers ?? []

  // The side named in the address, else our own team's side, else red.
  const ourTeam = useOurTeam()
  const mine: Side | null = ourTeam === null ? null : red.includes(ourTeam) ? 'red' : blue.includes(ourTeam) ? 'blue' : null
  const asked = params.get('side')
  const side: Side = asked === 'blue' || asked === 'red' ? asked : mine ?? 'red'
  const ours = side === 'red' ? red : blue
  const theirs = side === 'red' ? blue : red
  const season = seasonOf(eventKey)
  const eventName = useEventName(eventKey)
  const replays = useReplays(eventKey)
  const name = match ? matchLabel(match) : matchNameFromKey(matchKey)
  // The strategy workbench and coach inputs are the strategy tools; the drive team reads the saved plan in the brief.
  // Signed out (open access, a page on its own): as before.
  const { signedIn, can } = useAuth()
  const tools = !signedIn || can('strategy_tools')
  const setSide = (next: Side) => {
    const nextParams = new URLSearchParams(params)
    nextParams.set('side', next)
    setParams(nextParams)
  }

  // New results update the numbers by themselves. A match already played keeps its pre-match prediction and plan.
  const [news, setNews] = useState(0) // counts the times new results arrived
  const [saved, setSaved] = useState(0) // counts the plans saved here, so the brief shows the newest
  const update = () => {
    matches.refresh()
    if (match?.result) return
    setNews((n) => n + 1)
    winProbability.refresh()
  }
  const ready = red.length === 3 && blue.length === 3

  return (
    <>
      <PageHeader title={name}
        crumbs={[{ to: season ? `/?season=${season}` : '/', label: season ? `${season} events` : 'Events' },
          { to: `/events/${encodeURIComponent(eventKey)}?tab=matches`, label: eventName }]}
        subtitle={match ? <><When value={match.scheduled_time} />{match.result && <> · result: <ResultCell match={match} /></>}</> : undefined}
        actions={<span className="header-actions">{replays.has(matchKey) && <ReplayLink className="button-link" matchKey={matchKey} name={name}>Watch replay</ReplayLink>}
          <PageLink hideWhenBlocked className="button-link" to={`${reportPath(matchKey)}${side === 'blue' ? '?side=blue' : ''}`}>Print or share</PageLink></span>} />
      <DataFreshness eventKey={eventKey} onChanged={update} />
      {matches.error != null && !match && <ResourceView resource={matches} what="match list">{() => null}</ResourceView>}
      <section className="card match-hero" aria-labelledby="winprob-heading">
        <h2 id="winprob-heading" className="visually-hidden">Chance to win</h2>
        {(red.length > 0 || blue.length > 0) && (
          <p className="alliances-line"><AllianceTeams teams={red} eventKey={eventKey} tone="red" />{' '}
            <span className="muted">vs</span>{' '}<AllianceTeams teams={blue} eventKey={eventKey} tone="blue" /></p>
        )}
        <ResourceView resource={winProbability} what="win probability">
          {(data) => <CalibratedProbabilityView value={data.win_probability} ours={mine} />}
        </ResourceView>
        {match?.result && <p className="small muted">This is the chance before the match was played.</p>}
      </section>
      <PredictionNote model={winProbability.data?.model_type} evidence={[winProbability.data?.evidence]} />
      <fieldset className="side-choice">
        <legend>Brief for</legend>
        {(['red', 'blue'] as Side[]).map((s) => (
          <label key={s} className="inline">
            <input type="radio" name="side" value={s} checked={side === s} onChange={() => setSide(s)} />
            {s === 'red' ? 'Red alliance' : 'Blue alliance'}{mine === s && ' (us)'}
          </label>
        ))}
      </fieldset>
      {ready ? <MatchBrief match={{ matchKey, eventKey, red, blue, side, asOf: match?.result ? match.scheduled_time : null }} news={news} saved={saved} />
        : !matches.loading && !matches.error && <p className="notice notice-warn">This match does not have three teams on each alliance yet, so there is no brief to show.</p>}
      {tools && ready && (
        <Fold title="Make or compare plans" hint="The AI's plan beside yours, and saving yours">
          <PlanTools key={`${side}:${ours.join(',')}`} matchKey={matchKey} eventKey={eventKey} side={side} ours={ours} theirs={theirs}
            news={news} onSaved={() => setSaved((n) => n + 1)} />
        </Fold>
      )}
      {tools && ready && (
        <Fold title="Report a robot problem" hint="A robot that cannot play, or cannot score in one part">
          <RecordObservation eventKey={eventKey} teams={[...red, ...blue]} />
        </Fold>
      )}
    </>
  )
}

/** The plan comparison. It loads when its section is first opened: trying every plan is slow for the server. */
function PlanTools({ matchKey, eventKey, side, ours, theirs, news, onSaved }: { matchKey: string; eventKey: string; side: Side;
  ours: number[]; theirs: number[]; news: number; onSaved: () => void }) {
  const recommendation = useResource((s) => dashboardApi.matchRecommend(matchKey, { side }, s), `recommend:${matchKey}:${side}`)
  // New results never change a plan someone is comparing: that waits for a tap.
  const [upTo, setUpTo] = useState(news)
  return (
    <>
      {news > upTo && (
        <p className="notice notice-info" role="status">New results have come in since this plan was made.{' '}
          <button type="button" className="secondary" onClick={() => { setUpTo(news); recommendation.refresh() }}>
            Update the plan</button></p>
      )}
      <p className="small muted">The odds here are worked out separately from the chance to win above, so the two can differ.</p>
      <StrategyWorkbench side={side} recommendation={recommendation} ours={ours} theirs={theirs}
        ops={{ compare: (body, signal) => dashboardApi.matchCompare(matchKey, body, signal) }}
        coachActions={(coach, valid) => <SaveCoachStrategy eventKey={eventKey} matchKey={matchKey} strategy={coach} valid={valid} onSaved={onSaved} />} />
    </>
  )
}

/** A made-up match's chance to win, with what it rests on (the strategy lab). */
export function WinProbabilityView({ data }: { data: WinProbabilityResponse }) {
  return (
    <>
      <CalibratedProbabilityView value={data.win_probability} />
      {data.model_type !== SCORE_RATING && <>
        <details>
          <summary>Where each team&apos;s EPA comes from</summary>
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
