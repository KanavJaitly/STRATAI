// Plain-language labels and number formatting for API values (P8-Q4).

import type { Measure } from '../api/generated'

/** Plain names and explanations of the validation labels the API serves. The badge shows the name; the served label
 * stays on the element (data-status). An unknown label is shown with its underscores as spaces. */
export const VALIDATION_LABELS: Record<string, { name: string; text: string; tone: 'ok' | 'wait' | 'warn' | 'bad' | 'old' }> = {
  approximately_calibrated_qualification: { tone: 'wait', name: 'Roughly accurate',
    text: 'Close to real results in 2026 qualification matches, but it did not pass every accuracy check. Not checked for other matches.' },
  validated_playoff_success: { tone: 'ok', name: 'Proven for playoffs',
    text: 'Predictions of how far an alliance gets in the playoffs passed their accuracy check.' },
  validated_playoff: { tone: 'ok', name: 'Proven for one playoff match',
    text: 'Predictions of single playoff matches passed their accuracy check.' },
  validated: { tone: 'ok', name: 'Proven', text: 'Checked against real results and passed.' },
  validated_as_measured: { tone: 'ok', name: 'Accuracy measured',
    text: 'Its accuracy was measured against real results; the note says how close it was.' },
  moderate_held_out: { tone: 'wait', name: 'Fairly good order',
    text: 'The order was fairly close to real results. Only the order means anything, not the size of the numbers.' },
  descriptive: { tone: 'old', name: 'Recorded fact', text: 'Comes from what has already happened. It is not a prediction.' },
  descriptive_definition_pending: { tone: 'warn', name: 'Still being defined',
    text: 'Comes from scouting reports, but the team has not settled exactly what this number should mean.' },
  not_validated: { tone: 'warn', name: 'Not proven yet', text: 'This has not passed an accuracy check. Use it as a guide only.' },
  not_validated_against_outcomes: { tone: 'warn', name: 'Rule of thumb',
    text: 'A simple rule, not checked against real match results.' },
  heuristic_not_validated_against_outcomes: { tone: 'warn', name: 'Rule of thumb',
    text: 'A simple rule, not checked against real match results.' },
  insufficient_data: { tone: 'bad', name: 'Too little data', text: 'There is not enough data to give a number.' },
}

/** The model that predicts from final scores alone (docs/ml_models.md section 14): it uses no EPA. */
export const SCORE_RATING = 'score_rating'

/** A served code with no plain text: underscores become spaces, so no raw identifier is shown. */
export function plainCode(code: string): string {
  return code.replaceAll('_', ' ')
}

export function statusName(status: string): string {
  return Object.hasOwn(VALIDATION_LABELS, status) ? VALIDATION_LABELS[status].name : plainCode(status)
}

/** Plain names for the EPA sources and per-team EPA states the API serves. */
const EPA_TEXT: Record<string, string> = {
  d18_statbotics_primary: 'Statbotics (saved copy)',
  p5_live_statbotics: 'live Statbotics',
  statbotics: 'Statbotics',
  fallback_stratai: 'StratAI estimate',
  current: 'up to date',
  stale: 'out of date',
  withheld: 'not used',
  withheld_no_prior_event: 'no earlier event to take it from',
}

export function epaText(code: string): string {
  return Object.hasOwn(EPA_TEXT, code) ? EPA_TEXT[code] : plainCode(code)
}

/** Where a team's EPA comes from: "Statbotics, from event 2026dal, up to date". With the event being looked at, an EPA from
 * an earlier season's game says so instead of "up to date": those points are not this game's. */
export function epaSourceText(epa: { epa_value_source: string | null; source_event_key: string | null; epa_source_state: string | null },
  eventKey?: string): string {
  const oldGame = !!eventKey && !!epa.source_event_key && epa.source_event_key.slice(0, 4) < eventKey.slice(0, 4)
  return [epa.epa_value_source && epaText(epa.epa_value_source), epa.source_event_key && `from event ${epa.source_event_key}`,
    oldGame ? `the ${epa.source_event_key!.slice(0, 4)} game, so not points in this one` : epa.epa_source_state && epaText(epa.epa_source_state),
  ].filter(Boolean).join(', ')
}

export function formatNumber(value: number, digits = 1): string {
  const text = value.toLocaleString(undefined, { maximumFractionDigits: digits, minimumFractionDigits: 0 })
  return text === '-0' ? '0' : text // a small negative value rounded to zero has no sign
}

/** Plain text for the API's absence reasons. The raw reason stays on the element (title and data-reason); an unknown
 * reason is shown exactly as served. */
const REASON_TEXT: Record<string, string> = {
  // both mean: no qualifying earlier event with an EPA (ml/ratings/provider.py, epa_states.py, D13)
  no_prior_concluded_event_epa: 'no EPA yet: no finished earlier event to take it from',
  withheld_no_prior_event: 'no EPA yet: no finished earlier event to take it from',
  no_completed_matches_before_as_of: 'no matches played yet',
  undefined_for_these_scores: 'cannot be worked out from these scores',
  no_matches_with_a_score_breakdown_before_as_of: 'no detailed scores yet',
  score_breakdown_not_set_up_for_this_season: 'not available yet for this new game',
  not_played: 'not played yet',
  not_scheduled_before_as_of: 'later than the time you chose',
  no_scheduled_time: 'no scheduled time',
  model_not_loaded: 'the prediction model is not installed',
  alliance_incomplete: 'needs a full three-team alliance',
  'alliance incomplete': 'needs a full three-team alliance',
  insufficient_data: 'not enough data',
  // validation qualifiers and refusal codes
  m7_gate_failed: 'only checked for qualification matches; it did not pass the overall accuracy check',
  p6_m10_gate_failed: 'the strategy model did not pass its accuracy check',
  p6_m10b_not_accepted: 'the newer strategy model is not accepted yet',
  p6_m10_evaluation_not_recorded: 'the strategy model has no accuracy check on record',
  playoff_scope: 'this is a playoff match; the model was only checked on qualification matches',
  playoff_model_unavailable: 'the AI strategy tool does not cover playoff matches',
  range_coverage_not_measured: 'nobody has measured how often the real result lands in this range',
  canonical_tba_record: 'the official result from The Blue Alliance',
  epa_incomplete: 'some teams have no EPA',
  // Audit 2026-11-26 (workstream 3): where a validation label may be claimed (ml/validation_scope.py).
  training_season: 'the model learned from this season, so this does not show how well it predicts',
  not_validated_for_2027: 'not tested on the 2027 game, only on 2026 matches after that season ended',
  few_matches_this_season: 'less certain: a team here has played fewer than 3 matches this season',
  retrospective_2026_only: 'only tested on 2026 matches after that season ended',
  outside_measured_window: 'only tested later in qualification than this',
  evidence_retrospective_2026: 'only tested on 2026; not confirmed on a new season yet',
  schedule_includes_epa_incomplete_match: 'the schedule includes a match where a team has no EPA',
  epa_source_incomplete: 'EPA data is incomplete for this event',
  epa_source_not_loaded: 'EPA data is not loaded',
  epa_source_pending: 'EPA data is still loading',
  epa_source_later_season: 'the EPA comes from a later season',
  epa_source_unresolvable: 'the EPA source could not be found',
  live_refresh_not_yet_validated: 'live EPA updates have not been checked for accuracy',
  statbotics_unprocessed_72h: 'Statbotics has not processed this event for 72 hours, so StratAI\'s own estimate is used',
  strategy_effect_unmeasured: 'nobody has measured how much the strategy changes the result',
  coach_observation_effect_unmeasured: 'nobody has measured how much coach reports change the result',
  defense_effect_insufficient_data: 'too little scouting data to measure defense',
  feeding_effect_insufficient_data: 'too little scouting data to measure feeding',
  unspecified_context: 'the kind of match is not known',
  prediction_season_absent: 'no data for this season',
  probit_index_not_finite: 'the model could not work out a number',
  not_produced_by_any_engine: 'not produced yet',
  not_approved: 'the season rules are not approved',
  refusal_only: 'not available yet',
  writes_disabled: 'saving is turned off on this site',
}

export function reasonText(reason: string): string {
  if (Object.hasOwn(REASON_TEXT, reason)) return REASON_TEXT[reason]
  const colon = reason.indexOf(':')
  if (/^insufficient_data: fewer than \d+ scouting observations$/.test(reason)) return reasonText(reason.slice(colon + 1).trim())
  if (colon > 0 && Object.hasOwn(REASON_TEXT, reason.slice(0, colon).trim())) {
    return `${REASON_TEXT[reason.slice(0, colon).trim()]}:${reason.slice(colon + 1)}`
  }
  const fewer = /^fewer_than_(\d+)_completed_matches_before_as_of$/.exec(reason)
  if (fewer) return `fewer than ${fewer[1]} matches played yet`
  const ratings = /^fewer than (\d+) scouting observations$/.exec(reason)
  if (ratings) return `needs at least ${ratings[1]} scouting reports`
  return plainCode(reason) // an unknown reason: underscores as spaces, otherwise as served
}

/** The strategy engine's own fixed labels, in everyday words; any other text is shown as served. */
export function comparisonText(label: string): string {
  if (label === 'indistinguishable at model resolution') return 'too close to tell apart'
  if (label.startsWith('differs by at least one display step')) return 'different odds, which does not prove either plan is better'
  if (label.startsWith('not comparable')) return 'not known: there are no odds for one of the plans'
  return label
}

/** The engine's selection note says the odds of the best of many plans are not an unbiased probability. */
export function selectionText(evaluated: number): string {
  return `The plan with the highest odds of the ${evaluated.toLocaleString()} tried. The best of many estimates usually looks better `
    + 'than it really is, and nobody has measured how much a plan changes the result, so treat this as an idea, not a promise.'
}

/** A date and time without seconds; the exact time stays in the element's title. */
export function dateTimeText(value: string | number): string {
  return new Date(value).toLocaleString(undefined, { dateStyle: 'medium', timeStyle: 'short' })
}

const day = (iso: string) => new Date(`${iso}T12:00:00`)

/** "Mar 6, 2026" for a date without a time. */
export function dateText(iso: string): string {
  return day(iso).toLocaleDateString(undefined, { month: 'short', day: 'numeric', year: 'numeric' })
}

/** A served reason as a sentence of its own: a capital and one full stop. */
export function sentence(text: string): string {
  return `${text.charAt(0).toUpperCase()}${text.slice(1).replace(/\.$/, '')}.`
}

/** "Mar 6–8, 2026", "Mar 30 – Apr 1, 2026", or one day. Null without a start date. */
export function dateRangeText(start: string | null | undefined, end?: string | null): string | null {
  if (!start) return null
  if (!end || end === start) return dateText(start)
  const [a, b] = [day(start), day(end)]
  const short = (d: Date) => d.toLocaleDateString(undefined, { month: 'short', day: 'numeric' })
  if (a.getFullYear() !== b.getFullYear()) return `${dateText(start)} – ${dateText(end)}`
  return a.getMonth() === b.getMonth() ? `${short(a)}–${b.getDate()}, ${b.getFullYear()}` : `${short(a)} – ${short(b)}, ${b.getFullYear()}`
}

/** Reasons that hold for every prediction StratAI makes: the page's one note says them (PredictionNote), not each number. */
const SAID_ONCE = new Set(['not_validated_for_2027', 'retrospective_2026_only', 'evidence_retrospective_2026', 'm7_gate_failed',
  'p6_m10_gate_failed', 'p6_m10b_not_accepted', 'p6_m10_evaluation_not_recorded', 'strategy_effect_unmeasured', 'coach_observation_effect_unmeasured',
  'live_refresh_not_yet_validated', 'canonical_tba_record', 'playoff_scope', 'defense_effect_insufficient_data', 'feeding_effect_insufficient_data'])

/** The reasons that are about this one number, such as a team that has barely played. */
export function ownReasons(reasons: readonly (string | null | undefined)[]): string[] {
  return [...new Set(reasons.filter((r): r is string => !!r && !SAID_ONCE.has(r)))]
}

/** Why the strategy tool gives no odds, one sentence per cause. The API names every missing input of every team
 * (`missing_input:<team>:<input>`), up to 30 codes; a person needs the teams, once. */
export function strategyUnavailable(reasons: string[]): string[] {
  const teams = new Set<string>()
  const out: string[] = []
  let scale = false
  for (const reason of reasons) {
    const missing = /^missing_input:(\d+):(\w+)$/.exec(reason)
    if (!missing) out.push(sentence(reasonText(reason)))
    else if (missing[2] === 'score_scale') scale = true
    else teams.add(missing[1])
  }
  if (teams.size) out.push(`No EPA to use yet for ${teams.size === 1 ? 'team' : 'teams'} ${[...teams].join(', ')}.`)
  if (scale) out.push('Too few matches have been played this season to compare scores.')
  return out
}

/** The one reason every measure in a group is absent for, or null when any is present or the reasons differ. A view
 * states that reason once and hides it in the cells (`hideReason`), so the reason is never lost. */
export function sharedAbsence(measures: Measure[]): string | null {
  if (!measures.length || measures.some((m) => m.value !== null)) return null
  const reason = measures[0].absent_reason
  return reason && measures.every((m) => m.absent_reason === reason) ? reason : null
}

/** The served P(red wins), whichever field it came in, or null. */
export function servedChance(value: { validated_value?: number | null; unvalidated_value?: number | null }): number | null {
  return value.validated_value ?? value.unvalidated_value ?? null
}
