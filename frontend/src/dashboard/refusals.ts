// One map from the API's refusal codes to what a person should understand (P8-Q5). A refusal is a truthful
// state of the system, not a crash. The code and the server's own message are always shown with it, and an
// unknown code falls back to the server's message.

export type RefusalKind =
  | 'unavailable' // a model, data source or record the result needs is not available here
  | 'blocked' // a governance gate has not passed (rulesets, PX gates)
  | 'not_found' // the thing asked for does not exist
  | 'input' // the request itself cannot be answered as asked
  | 'failure' // the API failed or could not be reached

export interface RefusalInfo {
  title: string
  explanation: string
  kind: RefusalKind
}

export const REFUSALS: Record<string, RefusalInfo> = {
  model_not_loaded: { kind: 'unavailable', title: 'Prediction not available',
    explanation: 'The prediction model is not installed on this server yet. The prediction appears once it is.' },
  epa_source_not_loaded: { kind: 'unavailable', title: 'EPA not available',
    explanation: 'StratAI has no EPA numbers loaded right now, so nothing that needs EPA can be shown.' },
  epa_source_incomplete: { kind: 'unavailable', title: 'Some EPA is missing',
    explanation: 'A team is missing the EPA from its last event. StratAI does not use an older number in its place.' },
  epa_source_pending: { kind: 'unavailable', title: 'EPA not ready yet',
    explanation: 'An event ended recently and its EPA has not come in yet. Try again later.' },
  insufficient_features: { kind: 'unavailable', title: 'Not enough data',
    explanation: 'StratAI knows nothing about these teams yet (or the match has no time), so it makes no prediction.' },
  rankings_unavailable: { kind: 'unavailable', title: 'Final rankings not available',
    explanation: 'The final qualification rankings have not come in yet, or are missing a team.' },
  selection_time_unavailable: { kind: 'unavailable', title: 'Not time for alliance selection yet',
    explanation: 'Qualification matches are not finished, or none are scheduled.' },
  playoff_inputs_insufficient: { kind: 'unavailable', title: 'Not enough data for the playoffs',
    explanation: 'Some data about a team is missing, and StratAI does not guess it.' },

  not_approved: { kind: 'blocked', title: 'Season rules not approved',
    explanation: 'Alliance selection needs this season\'s rules, entered from the manual and approved by an administrator. Until then there is no pick list.' },
  playoff_models_not_accepted: { kind: 'blocked', title: 'Playoff predictions not available',
    explanation: 'The playoff predictions have not passed their accuracy checks, so they are not shown.' },
  storage_integrity: { kind: 'blocked', title: 'Saved data looks damaged',
    explanation: 'A saved record does not match its check, so StratAI does not use it. Tell an administrator.' },
  event_excluded: { kind: 'blocked', title: 'Event not supported',
    explanation: 'The approved season rules leave this event out because it works differently.' },
  not_covered: { kind: 'blocked', title: 'Rules do not cover this event',
    explanation: 'The approved season rules do not say how many alliances an event of this size has.' },
  not_established: { kind: 'blocked', title: 'A rule is missing',
    explanation: 'Alliance selection here depends on a rule that has not been confirmed from an official source.' },
  not_supported: { kind: 'blocked', title: 'Selection format not supported',
    explanation: 'StratAI only handles the usual format, where the picking order reverses in the second round.' },
  wrong_season: { kind: 'blocked', title: 'Wrong season',
    explanation: 'These season rules are not for this event.' },

  event_not_found: { kind: 'not_found', title: 'Event not found',
    explanation: 'StratAI does not know this event.' },
  team_not_found: { kind: 'not_found', title: 'Team not at this event',
    explanation: 'This team is not in any match at this event.' },
  team_did_not_attend: { kind: 'not_found', title: 'Team not at this event',
    explanation: 'This team is not in any match at this event.' },
  metrics_not_computed: { kind: 'unavailable', title: 'Not worked out yet',
    explanation: 'The numbers for this team at this event are not ready yet. Try again later.' },
  match_not_found: { kind: 'not_found', title: 'Match not found',
    explanation: 'StratAI does not know this match.' },

  match_not_scheduled: { kind: 'input', title: 'Match has no time yet',
    explanation: 'This match has no scheduled time, so it cannot be predicted yet.' },
  match_context_unknown: { kind: 'input', title: 'Kind of match not known',
    explanation: 'StratAI cannot tell whether this is a qualification or a playoff match.' },
  alliance_incomplete: { kind: 'input', title: 'An alliance is not complete',
    explanation: 'Each alliance needs three teams.' },
  mixed_season_scale: { kind: 'input', title: 'These teams cannot be compared',
    explanation: 'Their scores come from different seasons, so they cannot be combined.' },
  invalid_strategy: { kind: 'input', title: 'Plan does not fit this match',
    explanation: 'The plan names a team or a job that does not fit this match.' },
  invalid_state: { kind: 'input', title: 'Picks out of order',
    explanation: 'These picks do not follow the event\'s rules or picking order.' },
  infeasible: { kind: 'input', title: 'No team left to pick',
    explanation: 'No team is available for a pick that has to be made.' },
  invalid_as_of: { kind: 'input', title: 'Time not valid',
    explanation: 'Choose a date and time that is not in the future.' },
  validation_error: { kind: 'input', title: 'Something was not filled in correctly',
    explanation: 'Check what you entered and try again.' },
  invalid_coach_input: { kind: 'input', title: 'This cannot be used',
    explanation: 'It was saved, but something in it is not valid, so StratAI will not use it.' },
  writes_disabled: { kind: 'blocked', title: 'Saving is turned off',
    explanation: 'This server does not allow changes.' },
  write_not_authorized: { kind: 'blocked', title: 'You cannot save this',
    explanation: 'This account is not allowed to make this change.' },

  internal_error: { kind: 'failure', title: 'Something went wrong',
    explanation: 'StratAI had a problem. Try again; if it keeps happening, tell an administrator.' },
  network_error: { kind: 'failure', title: 'Cannot reach StratAI',
    explanation: 'Check your internet connection and try again.' },
  timeout: { kind: 'failure', title: 'StratAI took too long to answer',
    explanation: 'Try again in a moment.' },
  malformed_response: { kind: 'failure', title: 'Something went wrong',
    explanation: 'StratAI sent an answer that could not be read. Try again.' },
}

export function refusalInfo(code: string, serverMessage: string): RefusalInfo {
  return REFUSALS[code] ?? { kind: 'failure', title: code.replaceAll('_', ' '), explanation: serverMessage }
}
