// Shapes of the Game Manual Manager, season-ruleset, readiness and historical-explorer endpoints
// (api/routes/manual_manager.py, api/routes/explorer.py) and the read-only analysis endpoints the explorer shows.
// The server validates everything; nothing here decides or approves anything.

export type ProcessingStatus = 'not_started' | 'running' | 'succeeded' | 'failed' | 'needs_resolution'

export interface ProcessingAttempt {
  attempt: number
  status: string
  started_at?: string
  finished_at?: string
  requested_by?: string
  error?: { code: string; message: string }
}

export interface ProcessingWarning {
  code: string
  message: string
  page?: number
  topic?: string
}

export interface ManualIdentity {
  seasons_found: number[]
  season: number | null
  revision: string | null
  team_update: number | null
  date: string | null
  title_line: string | null
  declared_season: number
  decision: 'identified' | 'resolved' | 'ambiguous' | 'wrong_season'
  reason: string
}

export interface ProcessingReport {
  status: 'succeeded'
  processor_version: string
  manual_sha256: string
  season: number
  page_count: number
  text_pages: number
  identity: ManualIdentity
  sections: number
  suggestions: number
  extraction_sha256: string
  warnings: ProcessingWarning[]
  authoritative: false
  note: string
}

export interface ProcessingState {
  manual_id: number
  season: number
  content_sha256: string
  processor_version: string
  status: ProcessingStatus
  attempts: ProcessingAttempt[]
  report: ProcessingReport | null
  identity_resolution: { season: number; resolved_by: string; note: string | null; resolved_at: string } | null
  retry_allowed: boolean
  claimed?: boolean
}

export interface Suggestion {
  rule: string
  target: string
  value: unknown
  page: number
  snippet: string
  status: 'machine_extracted_unverified'
}

export interface Extraction {
  processor_version: string
  manual_sha256: string
  season: number
  page_count: number
  identity: ManualIdentity
  pages: { page: number; chars: number; text_sha256: string; error: string | null }[]
  sections: { number: string; title: string; page: number }[]
  topics: Record<string, { pages: number[]; top_pages: number[]; mentions: number }>
  suggestions: Suggestion[]
}

export interface PageText {
  page: number
  chars: number
  text_sha256: string
  error: string | null
  text: string
}

export type RulesetStatus = 'draft' | 'awaiting_review' | 'approved' | 'superseded'

export interface RulesetVersion {
  id: number
  season: number
  version: number
  ruleset_json: Record<string, unknown>
  ruleset_sha256: string
  status: RulesetStatus
  created_by: string
  created_at: string
  submitted_at: string | null
  reviewed_by: string | null
  reviewed_at: string | null
  review_note: string | null
}

export interface ChecklistInfo {
  items: { id: string; title: string }[]
  guide: string
  control: string
  r15: string
}

export interface Worksheet {
  season: number
  template_from_season: number
  /** null: built from the approved copy shipped with the code, because the database holds none. */
  template_ruleset_id: number | null
  manual: { id: number; sha256: string; processed: boolean } | null
  proposal: Record<string, unknown>
  schema_errors: unknown[]
  verify: { path: string; reason: string; suggestions: Suggestion[]; manual_pages: number[] }[]
  unverified_marker: string
  saved: false
  note: string
}

export interface Coverage {
  events: number
  matches: number
  matches_played: number
  qualification_matches_played: number
  playoff_matches_played: number
  teams: number
  team_event_epa_rows: number
  team_metrics_rows: number
  events_with_metrics: number
  scouting_observations: number
  latest_update: string | null
  latest_match: string | null
  score_breakdown_adapter: boolean
  has_data: boolean
}

export interface Feature {
  key: string
  name: string
  consumes: string[]
  available: boolean
  reasons: string[]
  /** What an available feature still cannot answer this season ("available" means callable, not complete). */
  limitations: string[]
  route: string | null
  requires_human: string | null
}

export type TaskStatus = 'done' | 'failed' | 'ready_for_human' | 'ready_to_run' | 'blocked' | 'waiting_for_2027_data'

export interface Phase6Task {
  id: string
  title: string
  actor: string
  kind: string
  status: TaskStatus
  evidence: string | null
  evidence_exists: boolean
  depends_on: string[]
  waiting_on: string[]
  automatic: boolean
  authorizes: string
  never_by_manual_upload: true
}

export interface Readiness {
  season: number
  coverage: Coverage
  human_inputs: {
    manuals: (import('./types').Manual & { processing: { status: ProcessingStatus; report: ProcessingReport | null } })[]
    game_spec: { id: number; version: number; status: string; complete: boolean; created_by: string;
      reviewed_by: string | null } | null
    ruleset: {
      approved: { id: number; version: number; sha256: string; reviewed_by: string | null } | null
      latest: { id: number; version: number; status: string; created_by: string } | null
    }
  }
  features: Feature[]
  automation_boundary: { automatic: string[]; never_automatic: string[] }
  phase6?: {
    tasks: Phase6Task[]
    done_means: { done_means: string; met: boolean; reasons?: string[] }[]
    status: string
  }
}

export interface SeasonSummary {
  season: number
  coverage: Coverage
}

export interface EventSummary {
  event_key: string
  name: string
  event_code: string
  event_type: number | null
  start_date: string | null
  end_date: string | null
  city: string | null
  state_prov: string | null
  country: string | null
  /** The district's abbreviation (e.g. "fma"); null for events outside a district (regionals, championship). */
  district: string | null
  /** e.g. "FIRST Mid-Atlantic"; null outside a district. */
  district_name: string | null
  matches: number
  matches_played: number
  teams: number
}

export interface EventInfo {
  event_key: string
  season: number
  name: string
  start_date: string | null
  end_date: string | null
  city: string | null
  state_prov: string | null
  country: string | null
}

export interface EventTeam {
  team_number: number
  name: string | null
  city: string | null
  state_province: string | null
  country: string | null
  epa_total: string | null
  epa_auto: string | null
  epa_teleop: string | null
  epa_endgame: string | null
  wins: number | null
  losses: number | null
  ties: number | null
  matches_played: number | null
  metrics_computed: boolean
}

export interface EventMatch {
  match_key: string
  competition_level: string
  set_number: number | null
  match_number: number
  scheduled_time: string | null
  score_red: number | null
  score_blue: number | null
  winning_alliance: string | null
  red: number[] | null
  blue: number[] | null
}

export interface TeamSeason {
  team: { team_number: number; name: string | null; city: string | null; state_province: string | null;
    country: string | null; rookie_year: number | null }
  season: number
  events: { event_key: string; name: string; start_date: string | null; end_date: string | null; epa_total: string | null;
    epa_auto: string | null; epa_teleop: string | null; epa_endgame: string | null; wins: number | null;
    losses: number | null; ties: number | null; matches_played: number | null; metrics_computed: boolean;
    /** Counted from the stored matches; null before the first result (absent from an API older than 2026-12-29). */
    results?: { played: number; wins: number; ties: number; losses: number; disqualified: number; no_winner: number;
      average_score: number | null } | null }[]
}

/** The analysis endpoints are shown as returned: their own validation statuses and evidence are the point. */
export type AnalysisBody = Record<string, unknown>

// --- Game manual structuring, search and revisions (2026-11-28; data/manual_structure.py, data/manual_search.py) ---

export type Unverified = 'machine_extracted_unverified'

export interface ManualDocument {
  version: string | null
  version_votes: Record<string, number>
  version_note: string | null
  section_versions: Record<string, { title: string; version: string }>
  document_type: 'game_manual' | 'team_update' | 'unknown'
  season: number | null
  title_line: string | null
}

export interface StructureConflict {
  kind: 'multiple_definitions' | 'undefined_reference' | 'empty_definition'
  rule_id: string
  reference?: string
  page?: number
  pages?: number[]
  note: string
}

export interface StructureSummary {
  stage_version: string
  manual_sha256: string
  season: number
  document: ManualDocument
  rule_families: Record<string, number>
  rules: number
  conflicts: number
  scoring_tables: { table: string | null; caption: string; page: number; columns: string[]; flags: string[]; rows: number }[]
  checks: { code: string; [key: string]: unknown }[]
  /** Pages without text: blank (nothing drawn) or image-only (read by the OCR stage). */
  ocr: { image_only_pages: number[]; blank_pages?: number[]; status: string; classified_by?: string; note?: string }
  /** The OCR stage (data/manual_ocr.py): what it has read of the image-only pages and figures. */
  ocr_stage?: OcrStage
  authoritative: false
  status: Unverified
  note: string
  conflict_list?: StructureConflict[]
  rule_check?: { rules: number; verified: number; problems: { rule_id: string; problem: string; page?: number }[] }
}

export interface RuleSection { number: string | null; title: string | null }

export interface RuleSummary {
  rule_id: string
  family: string
  title: string | null
  page: number
  pages: number[]
  section: RuleSection
  penalty_terms: string[]
  periods: string[]
  references: string[]
  referenced_by: string[]
  flags: string[]
  confidence: 'high' | 'medium' | 'low'
}

export interface RuleDetail extends RuleSummary {
  marked: boolean
  text: string | null
  violation: string | null
  notes: string | null
  top_section: RuleSection
  modality: { prohibition: boolean; requirement: boolean; permission: boolean }
  exceptions: string[]
  conditions: string[]
  terms: string[]
  section_references: string[]
  status: Unverified
  manual_id: number
  season: number
  document_version: string | null
}

export interface ScoringRow {
  group: string | null
  label: string
  values: Record<string, number | null>
  unassigned_values: string[]
  flags: string[]
  conditions: string[]
  marked: boolean
  confidence: 'high' | 'medium' | 'low'
  page: number
  status: Unverified
}

export interface ScoringTable {
  table: string | null
  caption: string
  page: number
  columns: string[]
  rows: ScoringRow[]
  /** Printed cells with no number (2023's co-op bonus lowers a threshold this way): never values, always for review. */
  text_cells?: { page: number; text: string; flags: string[]; status: Unverified }[]
  pages?: number[]
  flags: string[]
  status: Unverified
  method: string
  note: string
}

export interface SeasonDocument {
  manual_id: number
  season: number
  game_name: string
  filename: string
  content_sha256: string
  uploaded_at: string
  uploaded_by: string
  processing_status: string
  structured: boolean
  document_type: string | null
  version: string | null
  section_versions: Record<string, { title: string; version: string }>
  rules: number
  scoring_tables: number
  conflicts: number
  revision_status: 'current' | 'historical_revision' | 'not_structured'
  newer_uploads_not_current: { manual_id: number; filename: string; processing_status: string; structured: boolean;
    document_type: string | null }[]
  coverage?: { pages: number; image_only_pages: number[]; ocr_status: string; ocr_pages_searched: number[];
    unsearchable_pages: number[] } | null
}

export interface SearchCitation {
  manual_id: number
  season: number
  game_name: string
  filename: string
  content_sha256: string
  document_version: string | null
  revision_status: SeasonDocument['revision_status']
  page: number | null
  section: RuleSection | null
  rule_id: string | null
}

export interface SearchResult {
  kind: 'rule' | 'passage'
  score: number | null
  evidence_type: 'rule_text' | 'manual_text' | 'ocr_text_unverified'
  citation: SearchCitation
  passage: string
  rule_id?: string
  title?: string | null
  violation?: string | null
  confidence?: 'high' | 'medium' | 'low'
  flags?: string[]
  conflicted?: boolean
  other_definition_pages?: number[]
  interpretation?: { evidence_type: 'machine_interpretation_unverified'; penalty_terms: string[]; periods: string[];
    references: string[]; referenced_by: string[] }
}

export interface SearchAnswer {
  season: number
  query: string
  answer_status: 'found' | 'insufficient_evidence' | 'no_structured_manual'
  reason?: string
  searched: { manual_id: number; filename: string; version: string | null; revision_status: string }[]
  newer_uploads_not_current: SeasonDocument['newer_uploads_not_current']
  coverage?: SearchCoverage
  results: SearchResult[]
  note: string
}

/** Which pages an answer could search (data/manual_search.py): never presented as complete when it is not. */
export interface SearchCoverage {
  fully_searchable: boolean
  unsearchable_pages: { manual_id: number; filename: string; pages: number[]; ocr_status: string }[]
  /** Whether OCR has read every figure of the searched documents. */
  figures_searched?: boolean
  blank_pages?: { manual_id: number; pages: number[] }[]
  note: string
}

export interface OcrStage {
  status: 'not_run' | 'running' | 'ocr_applied' | 'ocr_unavailable'
  complete: boolean
  engine?: { name: string; version: string | null; model_sha256: string | null } | null
  image_only_pages: number[]
  blank_pages: number[]
  figures_found?: number | null
  figures_read: number
  figures_with_text: number
  figures_unprocessed?: number
  unprocessed_pages: number[]
  needs_ocr_for_pages: boolean
}

export interface RevisionComparison {
  old: { manual_id: number; season: number; version: string | null }
  new: { manual_id: number; season: number; version: string | null }
  same_season: boolean
  rules: { added: string[]; removed: string[]; changed: { rule_id: string; fields: string[]; similarity: number;
    old: { page: number; title: string | null }; new: { page: number; title: string | null }; diff: string[] }[] }
  scoring_rows: { added: string[]; removed: string[]; changed: { table: string; row: string;
    old_values: Record<string, number | null>; new_values: Record<string, number | null> }[] }
  specs_from_old_document: { spec_id: number; version: number; status: string }[]
  review_needed: boolean
  note: string
}

export interface GameSpecWorksheet {
  spec_json: Record<string, unknown>
  markers: number
  needs_attention: { row: string | null; page?: number; reason: string; flags?: string[] }[]
  not_extracted: string[]
  tables_used: { table: string | null; caption: string; page: number; columns: string[] }[]
  status: 'machine_prefilled_unverified'
  saved: false
  note: string
}

// --- Automated GameSpec verification (2026-11-28; data/game_spec_verification.py) ---------------------------------

export type VerificationState = 'draft' | 'machine_verified' | 'needs_review' | 'rejected' | 'awaiting_review'
  | 'approved' | 'superseded'

export interface VerificationItem {
  item: string
  note?: string
  page?: number
  table?: string
  row?: string
  spec?: unknown
  source?: unknown
  value?: unknown
  method_a?: unknown
  method_b_numbers?: number[]
  condition?: string
  text_cell?: string
  correction?: { path: (string | number)[]; from: unknown; to: unknown } | null
  [key: string]: unknown
}

export interface VerificationReport {
  verifier: string
  manual_id: number
  season: number
  result: 'machine_verified' | 'needs_review'
  counts: { verified: number; discrepancies: number; missing: number; ambiguous: number;
    unsupported_interpretations: number }
  verified: VerificationItem[]
  discrepancies: VerificationItem[]
  missing: VerificationItem[]
  ambiguous: VerificationItem[]
  unsupported_interpretations: VerificationItem[]
  recommended_corrections: { path: (string | number)[]; from: unknown; to: unknown }[]
  markers_remaining: boolean
  rule_check?: { rules: number; verified: number; problems: unknown[] }
  note: string
}

export interface SpecVerification {
  spec_id: number
  version: number
  status: string
  state: VerificationState
  manual_id: number | null
  report: VerificationReport | null
}

export interface SpecVerificationRun {
  spec_id: number
  state: VerificationState
  report: VerificationReport
  corrected_spec: { id: number; version: number; state: 'draft' } | null
}
