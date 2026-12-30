// The client for team accounts: sign-up, sign-in, passwords, Team Management, team scouting and the live draft
// (docs/team_workspaces.md). Every route it calls is listed in WORKSPACE_ENDPOINTS, which
// tests/test_frontend_workspace_contract.py checks against the API's live OpenAPI schema in both directions.
//
// The session is an HttpOnly cookie the browser sends on its own (the API is on this origin: the Vite proxy locally,
// the Vercel rewrite when hosted). Nothing here ever reads or stores it. Every write carries X-StratAI-CSRF.

import { API_BASE } from '../api/client'
import { requestJson } from '../api/http'
import type { Strategy } from '../api/generated'
import { forgetSavedCopies } from '../api/savedCopies'

export const CSRF_HEADER = 'X-StratAI-CSRF'

type Method = 'GET' | 'POST'

export const WORKSPACE_ENDPOINTS = {
  session: ['GET', '/auth/session'],
  signup: ['POST', '/auth/signup'],
  login: ['POST', '/auth/login'],
  logout: ['POST', '/auth/logout'],
  changePassword: ['POST', '/auth/password/change'],
  forgotPassword: ['POST', '/auth/password/forgot'],
  resetPassword: ['POST', '/auth/password/reset'],
  networkCheck: ['GET', '/auth/network-check'],
  workspace: ['GET', '/workspace'],
  members: ['GET', '/workspace/members'],
  changeRole: ['POST', '/workspace/members/{membership_id}/role'],
  setStatus: ['POST', '/workspace/members/{membership_id}/status'],
  editMember: ['POST', '/workspace/members/{membership_id}/profile'],
  removeMember: ['POST', '/workspace/members/{membership_id}/remove'],
  settings: ['GET', '/workspace/settings'],
  saveSettings: ['POST', '/workspace/settings'],
  teamEvents: ['GET', '/workspace/team-events'],
  activity: ['GET', '/workspace/activity'],
  analytics: ['GET', '/workspace/analytics'],
  scouts: ['GET', '/workspace/scouting/scouts'],
  assignments: ['GET', '/workspace/scouting/assignments'],
  createAssignment: ['POST', '/workspace/scouting/assignments'],
  cancelAssignment: ['POST', '/workspace/scouting/assignments/{assignment_id}/cancel'],
  reports: ['GET', '/workspace/scouting/reports'],
  submitReport: ['POST', '/workspace/scouting/reports'],
  scoutingSummary: ['GET', '/workspace/scouting/summary'],
  scoutingTeams: ['GET', '/workspace/scouting/teams'],
  scoutingForms: ['GET', '/workspace/scouting/forms'],
  saveScoutingForm: ['POST', '/workspace/scouting/forms'],
  pits: ['GET', '/workspace/scouting/pits'],
  submitPit: ['POST', '/workspace/scouting/pits'],
  addPhoto: ['POST', '/workspace/scouting/photos'],
  photo: ['GET', '/workspace/scouting/photos/{photo_id}'],
  deletePhoto: ['POST', '/workspace/scouting/photos/{photo_id}/delete'],
  skills: ['GET', '/workspace/skills'],
  robotTypes: ['GET', '/workspace/robot-types'],
  roleIdeas: ['GET', '/workspace/role-ideas'],
  scoutingCoverage: ['GET', '/workspace/scouting/coverage'],
  predictionScorecard: ['GET', '/workspace/prediction-scorecard'],
  eventStandings: ['GET', '/workspace/event-standings'],
  savedPlans: ['GET', '/workspace/saved-plans'],
  matchReplays: ['GET', '/workspace/match-replays'],
  matchVideoFile: ['GET', '/workspace/match-video'],
  loadMatchVideo: ['POST', '/workspace/match-video/load'],
  previewScoutingImport: ['POST', '/workspace/scouting/imports/preview'],
  importScouting: ['POST', '/workspace/scouting/imports'],
  drafts: ['GET', '/workspace/alliance-selection/drafts'],
  startDraft: ['POST', '/workspace/alliance-selection/drafts'],
  draft: ['GET', '/workspace/alliance-selection/drafts/{record_id}'],
  recordDraftAction: ['POST', '/workspace/alliance-selection/drafts/{record_id}/actions'],
  undoDraftAction: ['POST', '/workspace/alliance-selection/drafts/{record_id}/undo'],
  correctDraftAction: ['POST', '/workspace/alliance-selection/drafts/{record_id}/corrections'],
  closeDraft: ['POST', '/workspace/alliance-selection/drafts/{record_id}/close'],
  reopenDraft: ['POST', '/workspace/alliance-selection/drafts/{record_id}/reopen'],
  refreshDraftSetup: ['POST', '/workspace/alliance-selection/drafts/{record_id}/setup'],
  draftRecommendations: ['GET', '/workspace/alliance-selection/drafts/{record_id}/recommendations'],
} as const satisfies Record<string, readonly [Method, string]>

type EndpointName = keyof typeof WORKSPACE_ENDPOINTS

export type Role = 'admin' | 'strategy' | 'drive' | 'scout' | 'base'
export type VerificationStatus = 'pending_verification' | 'verified' | 'rejected'

export interface SessionInfo {
  authenticated: boolean
  access_policy: 'open' | 'members'
  email_delivery_configured: boolean
  /** False when no team join code is configured, so sign-up is closed. */
  signup_open?: boolean
  /** False when the server's database lacks the account tables (migrations 0012 and 0015). */
  accounts_available?: boolean
  user?: { id: number; name: string; email: string }
  workspace?: { team_number: number; team_name: string; verification_status: VerificationStatus }
  role?: Role
  role_label?: string
  permissions?: string[]
  /** True when the signed-in account itself authorizes the writes its role allows (no write token). */
  account_writes?: boolean
}

export interface WorkspaceOverview {
  team_number: number
  team_name: string
  verification_status: VerificationStatus
  verified_at: string | null
  created_at: string
  settings: { default_event_key: string | null; scouting_instructions: string | null }
  active_members: number
  role: Role
  role_label: string
  permissions: string[]
}

export interface Member {
  membership_id: number
  user_id: number
  name: string
  email: string
  role: Role
  role_label: string
  status: 'active' | 'suspended'
  last_login_at: string | null
  joined_at: string
  is_self: boolean
}

/** One of the events the team is going to, with where it stands today. */
export interface TeamEvent {
  event_key: string
  name: string | null
  start_date: string | null
  end_date: string | null
  status: 'past' | 'happening' | 'upcoming' | null
}

/** The team's events and its current event: the pin when set, else happening now, else the next, else the latest. */
export interface TeamEvents {
  team_events: TeamEvent[]
  pinned_event_key: string | null
  current_event_key: string | null
  current_reason: 'pinned' | 'happening' | 'next' | 'most_recent' | null
  /** The instructions shown to scouters (only in the team-events answer every member reads). */
  scouting_instructions?: string | null
}

export interface TeamSettings extends TeamEvents {
  team_number: number
  team_name: string
  /** The current event (what the dashboards open on): computed, not set directly. */
  default_event_key: string | null
  team_event_keys: string[]
  scouting_instructions: string | null
}

export interface TeamSettingsChange {
  team_name?: string
  team_event_keys?: string[]
  pinned_event_key?: string | null
  scouting_instructions?: string | null
}

export interface ActivityEntry {
  id: number
  actor: string
  action: string
  action_label: string
  target: string | null
  details: Record<string, unknown>
  at: string
}

export interface ActivityPage {
  entries: ActivityEntry[]
  has_more: boolean
  actions: { action: string; label: string }[]
}

export interface TeamAnalytics {
  members_by_role: Record<Role, { active: number; suspended: number }>
  active_last_7_days: number
  never_signed_in: number
  scouting: {
    reports: number
    reports_last_7_days: number
    events: number
    open_assignments: number
    completed_assignments: number
    top_scouts: { name: string; reports: number }[]
  }
}

export interface Assignment {
  assignment_id: number
  event_key: string
  match_key: string
  competition_level: string | null
  set_number: number | null
  match_number: number | null
  scheduled_time: string | null
  team_number: number
  alliance_color: string | null
  assigned_user_id: number
  assigned_to: string
  status: 'assigned' | 'completed' | 'cancelled'
  created_at: string
  report_submitted: boolean
}

export type Answer = string | number | boolean
export interface ScoutingQuestion { id: string; label: string; type: 'number' | 'rating' | 'yes_no' | 'choice' | 'text'
  required: boolean; options?: string[] }
/** form_id is null until the team saves its own version of a form. */
export interface ScoutingFormVersion { form_id: number | null; questions: ScoutingQuestion[] }
export interface ScoutingForms { match: ScoutingFormVersion; pit: ScoutingFormVersion }
export interface StoredAnswer { id: string; label: string; type: ScoutingQuestion['type']; value: Answer }
export interface AnswerSummary { id: string; label: string; type: ScoutingQuestion['type']; answers: number
  average?: number; highest?: number; counts?: { value: Answer; count: number }[] }

interface FormAnswers { form_id: number | null; answers: Record<string, Answer>; notes: string | null; client_id?: string }
export interface ReportBody extends FormAnswers { match_key: string; team_number: number; defense_rating: number | null
  feeding_rating: number | null; assignment_id?: number | null }
export interface PitReportBody extends FormAnswers { event_key: string; team_number: number }
export interface PhotoBody { event_key: string; team_number: number; image_base64: string; client_id?: string }

export interface PitProgress { event_key: string; teams: { team_number: number; reports: number; photos: number }[] }

/** Everything the team recorded about one robot (GET /workspace/scouting/teams). */
export interface TeamNotes extends TeamScoutingSummary {
  notes: ScoutingReport[]
  pit: { event_key: string; answers: StoredAnswer[]; notes: string | null; submitted_at: string; scout: string } | null
  photos: { photo_id: number; event_key: string; taken_at: string; can_delete: boolean }[]
}

export interface ScoutingReport {
  report_id: number
  event_key: string
  match_key: string
  team_number: number
  defense_rating: number | null
  feeding_rating: number | null
  notes: string | null
  answers: StoredAnswer[]
  assignment_id: number | null
  submitted_at: string
  scout: string
}

export interface ScoutingSummary {
  event_key: string
  source: string
  method: string
  teams: TeamScoutingSummary[]
}

export interface TeamScoutingSummary {
    team_number: number
    reports: number
    scouts: number
    answers: AnswerSummary[]
    profile: {
      defense_score: number | null
      defense_observation_count: number
      defense_agreement: number | null
      defense_insufficient_data: boolean
      feeding_score: number | null
      feeding_observation_count: number
      feeding_agreement: number | null
      feeding_insufficient_data: boolean
    }
}

interface CallOptions {
  params?: Record<string, string | number>
  query?: Record<string, string | number | boolean | number[] | undefined | null>
  body?: unknown
  /** Writes wait for the server unless this is set: only for one the server stores once however often it is sent. */
  timeoutMs?: number
}

function path(name: EndpointName, params: Record<string, string | number> = {}): string {
  return WORKSPACE_ENDPOINTS[name][1].replace(/\{(\w+)\}/g, (_, key: string) => {
    if (!(key in params)) throw new Error(`missing path parameter ${key}`)
    return encodeURIComponent(String(params[key]))
  })
}

async function call<T>(name: EndpointName, options: CallOptions = {}): Promise<T> {
  const [method] = WORKSPACE_ENDPOINTS[name]
  let url = API_BASE + path(name, options.params)
  const query = Object.entries(options.query ?? {}).filter(([, v]) => v !== undefined && v !== null && v !== '')
  if (query.length) url += '?' + new URLSearchParams(
    query.flatMap(([k, v]) => (Array.isArray(v) ? v : [v]).map((one) => [k, String(one)]))).toString()
  const headers: Record<string, string> = {}
  let body: string | undefined
  if (method !== 'GET') headers[CSRF_HEADER] = '1'
  if (options.body !== undefined) {
    headers['Content-Type'] = 'application/json'
    body = JSON.stringify(options.body)
  }
  // As in api/client.ts: only reads time out; a write waits for the server's answer so it is never resubmitted blind.
  return requestJson<T>(url, { method, headers, body, timeoutMs: options.timeoutMs ?? (method === 'GET' ? undefined : 0) })
}

export const auth = {
  session: () => call<SessionInfo>('session'),
  signup: (body: { full_name: string; email: string; password: string; join_code: string }) =>
    call<SessionInfo>('signup', { body }).finally(forgetSavedCopies),
  login: (body: { email: string; password: string }) => call<SessionInfo>('login', { body }).finally(forgetSavedCopies),
  logout: () => call<{ authenticated: false }>('logout').finally(forgetSavedCopies),
  changePassword: (body: { current_password: string; new_password: string }) =>
    call<{ changed: true }>('changePassword', { body }),
  forgotPassword: (body: { email: string }) =>
    call<{ accepted: true; email_delivery_configured: boolean }>('forgotPassword', { body }),
  resetPassword: (body: { email: string; code: string; new_password: string }) =>
    call<SessionInfo>('resetPassword', { body }),
  /** Administrator diagnostic: how the server derives the rate-limit address behind the hosting proxies. */
  networkCheck: () => call<NetworkCheck>('networkCheck'),
}

export interface NetworkCheck {
  trusted_proxy_hops: number
  forwarded_entries: number
  rate_limit_address: string | null
  address_source: 'x_forwarded_for' | 'connecting_peer'
  consistent: boolean
  note: string
}

export const workspace = {
  overview: () => call<WorkspaceOverview>('workspace'),
  members: () => call<{ members: Member[] }>('members'),
  changeRole: (id: number, role: Role) => call<unknown>('changeRole', { params: { membership_id: id }, body: { role } }),
  setStatus: (id: number, status: 'active' | 'suspended') =>
    call<unknown>('setStatus', { params: { membership_id: id }, body: { status } }),
  editMember: (id: number, name: string) => call<unknown>('editMember', { params: { membership_id: id }, body: { name } }),
  removeMember: (id: number) => call<unknown>('removeMember', { params: { membership_id: id } }),
  settings: () => call<TeamSettings>('settings'),
  saveSettings: (body: TeamSettingsChange) => call<TeamSettings>('saveSettings', { body }),
  teamEvents: () => call<TeamEvents>('teamEvents'),
  activity: (query: { limit?: number; offset?: number; action?: string } = {}) =>
    call<ActivityPage>('activity', { query }),
  analytics: () => call<TeamAnalytics>('analytics'),
}

export type SkillName = 'scoring' | 'auto' | 'endgame' | 'defense' | 'feeding' | 'consistency'
export interface TeamSkill { standing: number | null; value: number | null; n: number | null
  missing: 'no_value' | 'too_few_reports' | 'too_few_teams' | 'not_scouted' | 'scouting_not_visible_to_you' | null }
/** Six skills of every team at one event, each compared with the others there (GET /workspace/skills). */
export interface EventSkills { event_key: string; as_of: string; season: number; min_teams: number
  skills: { skill: SkillName; source: string | null; teams_with_a_value: number }[]
  teams: { team_number: number; skills: Record<SkillName, TeamSkill> }[] }

export const teamSkills = (eventKey: string, asOf: string | null) =>
  call<EventSkills>('skills', { query: { event_key: eventKey, ...(asOf ? { as_of: asOf } : {}) } })

export type RobotType = 'scorer' | 'auto' | 'climber' | 'defender' | 'feeder' | 'all_round' | 'developing'
/** One team's type; `type` is null with `missing` saying why. */
export interface TeamType { team_number: number; type: RobotType | null; sure: boolean
  missing: 'too_few_matches' | 'skill_missing' | null; matches_watched: number; matches_defended: number; matches_fed: number }
/** What each robot seems to be, from our scouting (GET /workspace/robot-types). */
export interface EventRobotTypes { event_key: string; as_of: string; min_matches: number; teams: TeamType[]
  types: { type: RobotType; teams: number; matches_played: number; matches_won: number }[] }

export const robotTypes = (eventKey: string, asOf: string | null) =>
  call<EventRobotTypes>('robotTypes', { query: { event_key: eventKey, ...(asOf ? { as_of: asOf } : {}) } })

/** Who could take one role in a match; `team_number` is null with `missing` saying why. */
export interface RoleIdea { role: 'defense' | 'feeding'; team_number: number | null; target_team_number: number | null
  rating: number | null; reports: number | null; watch_more: number[]
  missing: 'not_enough_scouting' | 'nobody_rated_high_enough' | 'scoring_unknown' | 'better_off_scoring' | 'only_robot_has_the_other_role' | null }
/** Defending and feeding ideas for one side of a match, from our scouting (GET /workspace/role-ideas). */
export interface MatchRoleIdeas { match_key: string; side: 'red' | 'blue'; as_of: string; min_rating: number; ideas: RoleIdea[] }

export const roleIdeas = (matchKey: string, side: 'red' | 'blue') =>
  call<MatchRoleIdeas>('roleIdeas', { query: { match_key: matchKey, side } })

interface MatchName { match_key: string; competition_level: string | null; set_number: number | null; match_number: number | null }
/** One robot of our next matches, and how much our scouts have on it. */
export interface CoverageRobot { team_number: number; with_us: boolean; our_match: string; matches_watched: number
  defense_ratings: number; feeding_ratings: number; short_of: ('defense' | 'feeding')[]; watch: boolean; watch_in: string[] }
/** Who our scouts still need to watch (GET /workspace/scouting/coverage). */
export interface ScoutingCoverage { event_key: string; team_number: number; next_matches: number; ratings_needed: number
  matches_needed: number; robots: CoverageRobot[]; matches: (MatchName & { scheduled_time: string })[] }

export const scoutingCoverage = (eventKey: string) =>
  call<ScoutingCoverage>('scoutingCoverage', { query: { event_key: eventKey } })

interface CardSummary { matches: number; right: number; expected_right: number }
/** How often the win chances were right at one event (GET /workspace/prediction-scorecard). */
export interface PredictionScorecard { event_key: string; as_of: string; all: CardSummary; strong: CardSummary; close: CardSummary
  left_out: { even: number; no_number: number; tied: number }; enough_to_judge: boolean; min_to_judge: number
  tuned_on_this_season: boolean
  matches: (MatchName & { favorite: 'red' | 'blue' | null; chance: number | null; winner: 'red' | 'blue' | null
    right: boolean | null; left_out: 'even' | 'no_number' | 'tied' | null })[] }

export const predictionScorecard = (eventKey: string, asOf: string | null) =>
  call<PredictionScorecard>('predictionScorecard', { query: { event_key: eventKey, ...(asOf ? { as_of: asOf } : {}) } })

/** One team's place in the official qualification standings, as The Blue Alliance gives it. */
export interface Standing { team_number: number; rank: number; wins: number | null; losses: number | null; ties: number | null
  matches_played: number | null; ranking_score: number | null }
/** The official qualification standings (GET /workspace/event-standings); `teams` is empty before there are any. */
export interface EventStandings { event_key: string; stored_at: string | null; teams: Standing[] }

export const eventStandings = (eventKey: string) =>
  call<EventStandings>('eventStandings', { query: { event_key: eventKey } })

/** frcscout.app's match-video file (api/routes/match_video.py): what is loaded, loading it, and its replay pages. */
export interface MatchVideoFile { loaded: { season: number; teams: number; measured_at: string } | null }
export const matchVideoFile = () => call<MatchVideoFile>('matchVideoFile')
export const loadMatchVideo = () => call<MatchVideoFile>('loadMatchVideo')
export const matchReplays = (eventKey: string) =>
  call<{ event_key: string; match_keys: string[] }>('matchReplays', { query: { event_key: eventKey } })

/** The newest plan our coaches saved for each alliance of a match (GET /workspace/saved-plans). */
export interface SavedPlans { match_key: string; plans: { side: 'red' | 'blue'; author: string; saved_at: string | null; strategy: Strategy }[] }

export const savedPlans = (matchKey: string) => call<SavedPlans>('savedPlans', { query: { match_key: matchKey } })

export const teamScouting = {
  scouts: () => call<{ membership_id: number; name: string; role: Role }[]>('scouts'),
  assignments: (query: { mine?: boolean; event_key?: string; include_closed?: boolean } = {}) =>
    call<Assignment[]>('assignments', { query }),
  createAssignment: (body: { match_key: string; team_number: number; membership_id: number }) =>
    call<Assignment>('createAssignment', { body }),
  cancelAssignment: (id: number) => call<unknown>('cancelAssignment', { params: { assignment_id: id } }),
  reports: (query: { mine?: boolean; event_key?: string; team_number?: number } = {}) =>
    call<ScoutingReport[]>('reports', { query }),
  submitReport: (body: ReportBody, timeoutMs?: number) => call<ScoutingReport>('submitReport', { body, timeoutMs }),
  forms: () => call<ScoutingForms>('scoutingForms'),
  saveForm: (body: { kind: 'match' | 'pit'; based_on: number | null;
    questions: (Omit<ScoutingQuestion, 'id'> & { id?: string })[] }) => call<ScoutingFormVersion>('saveScoutingForm', { body }),
  teams: (eventKey: string, teams: number[]) => call<{ event_key: string; teams: TeamNotes[] }>('scoutingTeams',
    { query: { event_key: eventKey, team: teams } }),
  pits: (eventKey: string) => call<PitProgress>('pits', { query: { event_key: eventKey } }),
  submitPit: (body: PitReportBody, timeoutMs?: number) => call<unknown>('submitPit', { body, timeoutMs }),
  addPhoto: (body: PhotoBody, timeoutMs?: number) => call<unknown>('addPhoto', { body, timeoutMs }),
  photoUrl: (id: number) => API_BASE + path('photo', { photo_id: id }),
  deletePhoto: (id: number) => call<unknown>('deletePhoto', { params: { photo_id: id } }),
  summary: (eventKey: string) => call<ScoutingSummary>('scoutingSummary', { query: { event_key: eventKey } }),
}

// --- Uploading a ScoutRadioz CSV export (audit 2026-11-26, workstream 8; api/routes/scouting_import.py) ------------

export type ImportRowStatus = 'accepted' | 'rejected' | 'excluded' | 'duplicate' | 'already_imported' | 'conflict'

export interface ImportRow {
  row: number
  status: ImportRowStatus
  reason: string | null
  match_key: string | null
  team_number: number | null
  defense_rating: number | null
  feeding_rating: number | null
  has_notes: boolean
}

export interface RatingMappingInfo {
  column: string
  source_min: number
  source_max: number
  not_a_rating: string[]
  lowest_rating: number
}

export interface ScoutingImportPreview {
  file_sha256: string
  filename: string | null
  event_key: string
  season: number
  mapping: { defense_rating: RatingMappingInfo | null; feeding_rating: RatingMappingInfo | null; notes_columns: string[] }
  counts: { rows: number } & Record<ImportRowStatus, number>
  rows: ImportRow[]
}

export interface ScoutingImportResult extends ScoutingImportPreview {
  import: {
    run_id: number | null
    landed: number
    loaded: number
    not_loaded: { match_key: string; team_number: number | null; reason: string }[]
    metrics_recomputed: boolean
  }
}

export const scoutingImport = {
  preview: (body: { filename: string | null; content: string }) =>
    call<ScoutingImportPreview>('previewScoutingImport', { body }),
  confirm: (body: { filename: string | null; content: string; file_sha256: string }) =>
    call<ScoutingImportResult>('importScouting', { body: { ...body, confirm: true } }),
}

// --- Phase 11: the live alliance-selection draft record (docs/phase11.md) -----------------------------------------

export type DraftActionType = 'captain' | 'pick' | 'decline' | 'backup'

export interface ManualDraftRules {
  n_alliances: number
  picks_per_alliance: number
  declined_team_may_be_picked_later: boolean
  declined_team_may_become_captain: boolean | null
  captain_may_accept_higher_alliance: boolean
  backup_robots: boolean
}

export interface DraftSummary {
  record_id: number; record_uid: string; event_key: string; created_at: string; created_by: string
  record_seq: number; status: 'open' | 'closed'; picks_made: number; complete: boolean
}

export interface DraftEffectiveAction {
  action_id: string; slot_action_id: string; seq: number; type: DraftActionType; seed: number | null
  team_number: number; status: 'accepted' | 'overridden' | 'invalid' | 'not_applied'
  violation: { code: string; message: string } | null; override_reason: string | null; notes: string[]
  summary: string; recorded_by: string; recorded_at: string | null
}

export interface DraftHistoryItem {
  action_id: string; seq: number; type: string; summary: string; override_reason: string | null; in_effect: boolean
  superseded_by: string | null; recorded_by: string; recorded_at: string | null; source: string; mode: string
  /** The team (and alliance) the entry is about; absent or null for entries about no single team. */
  team_number?: number | null; seed?: number | null
}

export interface DraftRecord {
  record_id: number; record_uid: string; event_key: string; created_at: string; created_by: string
  can_record: boolean; team_number: number | null; record_seq: number; status: 'open' | 'closed'
  configured: boolean
  setup: { rules: ManualDraftRules & { source: string; ruleset_sha256: string | null; ruleset_variant: string | null;
    captain_rule_established: boolean }; ranks: [number, number][] | null; pool: number[] | null; missing: string[];
    provenance: Record<string, unknown> } | null
  value_kind: 'observed'
  alliances: { seed: number; captain: number | null; picks: number[]; projected_captain: number | null }[]
  turn: { index: number; round: number | null; seed: number; captain_named: boolean; expected_captain: number | null;
    expected_captain_reason: string | null } | null
  complete: boolean
  available: { team_number: number; rank: number | null; projected_captain_of: number | null; declined_earlier: boolean }[]
  unavailable: { team_number: number; reason: 'captain' | 'picked' | 'declined' | 'backup' | 'projected_captain';
    rank: number | null;
    seed: number | null }[]
  declined: { team_number: number; seed: number | null }[]
  backups: { team_number: number; seed: number | null }[]
  flags: { action_id: string; status: string; code: string | null; message: string | null }[]
  effective: DraftEffectiveAction[]
  history: DraftHistoryItem[]
}

export interface RecommendedTeam {
  team_number: number
  ordering_position: number | null
  win_event: { display: string | null; validation: { status: string; reasons: string[] } } | null
  reach_finals: { display: string | null; validation: { status: string; reasons: string[] } } | null
  configuration: number[] | null
  profile: Record<string, unknown> | null
  // P11-FB2 only (decision P11_FB2_DECISION_2026-11-14.md): the projection and its fixed-template reasons.
  projected_alliance_score?: { value: number; robots: number[]; fouls_included: boolean; method: string;
    validation: { status: string; reasons: string[] } } | null
  projection_members?: number[] | null
  fit?: { component: string; estimate: number; effective: number; gap: number; filled: number }[] | null
  qualification_rank?: number | null
  decline_flag?: string | null
  reasons?: string[] | null
}

export interface DraftRecommendations {
  record_id: number; record_seq: number; computed_at: string; status: 'current' | 'withheld'
  withheld: { code: string; message: string } | null
  value_kind: 'model_prediction'
  source: 'engine_p6_m7' | 'fallback_p11_fb1' | 'fallback_p11_fb2' | null
  validation: { status: string; reasons: string[] } | null
  engine_refusal: { code: string; message: string } | null
  seed: number | null; selecting_as: 'on_alliance' | 'projected_captain' | null; turns_before: number | null
  primary: RecommendedTeam | null; backups: RecommendedTeam[]; unranked_available: number[]
  excluded: { team_number: number; reason: string }[]; movement: string[]
  provenance: Record<string, unknown>; timing_ms: Record<string, number>
  /** P11-FB2 only: every available team's projection and reasons (ranked candidates first, in order). */
  candidate_projections?: RecommendedTeam[] | null
}

/** A stable id for an entry, created here so that a retried write is idempotent (and, in Phase 12, local-first). */
export function newActionId(): string {
  if (typeof crypto !== 'undefined' && 'randomUUID' in crypto) return crypto.randomUUID()
  return 'xxxxxxxx-xxxx-4xxx-8xxx-xxxxxxxxxxxx'.replace(/x/g, () => Math.floor(Math.random() * 16).toString(16))
}

export const liveDraft = {
  list: (eventKey?: string) => call<DraftSummary[]>('drafts', { query: { event_key: eventKey } }),
  start: (body: { event_key: string; manual_rules?: ManualDraftRules | null; record_uid?: string; action_id?: string }) =>
    call<DraftRecord>('startDraft', { body: { record_uid: newActionId(), action_id: newActionId(), ...body } }),
  get: (id: number) => call<DraftRecord>('draft', { params: { record_id: id } }),
  record: (id: number, body: { type: DraftActionType; seed: number | null; team_number: number;
    override_reason?: string | null; action_id?: string }) =>
    call<DraftRecord>('recordDraftAction', { params: { record_id: id },
      body: { action_id: newActionId(), client_recorded_at: new Date().toISOString(), ...body } }),
  undo: (id: number, targetActionId: string) =>
    call<DraftRecord>('undoDraftAction', { params: { record_id: id },
      body: { target_action_id: targetActionId, action_id: newActionId() } }),
  correct: (id: number, body: { target_action_id: string; replacement: { type: DraftActionType; seed: number | null;
    team_number: number } | null; override_reason?: string | null }) =>
    call<DraftRecord>('correctDraftAction', { params: { record_id: id }, body: { action_id: newActionId(), ...body } }),
  close: (id: number) => call<DraftRecord>('closeDraft', { params: { record_id: id }, body: { action_id: newActionId() } }),
  reopen: (id: number) => call<DraftRecord>('reopenDraft', { params: { record_id: id }, body: { action_id: newActionId() } }),
  refreshSetup: (id: number, manualRules?: ManualDraftRules | null) =>
    call<DraftRecord>('refreshDraftSetup', { params: { record_id: id },
      body: { action_id: newActionId(), manual_rules: manualRules ?? null } }),
  recommendations: (id: number) => call<DraftRecommendations>('draftRecommendations', { params: { record_id: id } }),
}
