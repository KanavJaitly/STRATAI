-- Scouting for a new game without a code change (2026-12-29): each team's own form questions, their answers on match
-- reports, pit scouting with photos, and an id the scout's phone gives each report so a resend is stored once.
-- Additive: no row changes, and the previous code keeps working with it, so apply it before the matching code.
-- Independent of 0018 (which waits until its code is live): scripts/check_manual_system.py --apply-0019.

-- Every saved version of a form. Never updated: a phone that was offline sends answers to the version it had.
CREATE TABLE IF NOT EXISTS scouting_form_versions (
    id                  BIGSERIAL PRIMARY KEY,
    workspace_id        BIGINT      NOT NULL REFERENCES workspaces (id) ON DELETE CASCADE,
    kind                TEXT        NOT NULL,
    questions           JSONB       NOT NULL,
    created_by_user_id  BIGINT      NOT NULL,
    created_at          TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    CONSTRAINT scouting_form_versions_workspace_id_unique UNIQUE (workspace_id, id),
    CONSTRAINT scouting_form_versions_author_fk FOREIGN KEY (workspace_id, created_by_user_id)
        REFERENCES team_memberships (workspace_id, user_id) DEFERRABLE INITIALLY DEFERRED,
    CONSTRAINT scouting_form_versions_kind_check CHECK (kind IN ('match', 'pit')),
    CONSTRAINT scouting_form_versions_questions_check CHECK (jsonb_typeof(questions) = 'array')
);
CREATE INDEX IF NOT EXISTS scouting_form_versions_latest ON scouting_form_versions (workspace_id, kind, id DESC);

-- Answers carry their question's label and type, so a report still reads correctly after the form changes.
ALTER TABLE workspace_scouting_reports ADD COLUMN IF NOT EXISTS answers JSONB NOT NULL DEFAULT '[]';
ALTER TABLE workspace_scouting_reports ADD COLUMN IF NOT EXISTS client_id UUID;
CREATE UNIQUE INDEX IF NOT EXISTS workspace_scouting_reports_client
    ON workspace_scouting_reports (workspace_id, user_id, client_id) WHERE client_id IS NOT NULL;
ALTER TABLE workspace_scouting_reports DROP CONSTRAINT IF EXISTS workspace_scouting_reports_answers_check;
ALTER TABLE workspace_scouting_reports ADD CONSTRAINT workspace_scouting_reports_answers_check
    CHECK (jsonb_typeof(answers) = 'array');
-- A report used to need a rating. Answers to the team's own questions are now enough on their own.
ALTER TABLE workspace_scouting_reports DROP CONSTRAINT IF EXISTS workspace_scouting_reports_rating_present_check;
ALTER TABLE workspace_scouting_reports ADD CONSTRAINT workspace_scouting_reports_rating_present_check
    CHECK (defense_rating IS NOT NULL OR feeding_rating IS NOT NULL OR answers <> '[]'::jsonb);

-- What a team saw and was told in another team's pit. Needs no match: pits are scouted before the schedule exists.
CREATE TABLE IF NOT EXISTS workspace_pit_reports (
    id              BIGSERIAL PRIMARY KEY,
    workspace_id    BIGINT      NOT NULL REFERENCES workspaces (id) ON DELETE CASCADE,
    user_id         BIGINT      NOT NULL,
    event_key       TEXT        NOT NULL REFERENCES events (event_key),
    team_number     INT         NOT NULL REFERENCES teams (team_number),
    answers         JSONB       NOT NULL DEFAULT '[]',
    notes           TEXT,
    client_id       UUID,
    submitted_at    TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    CONSTRAINT workspace_pit_reports_member_fk FOREIGN KEY (workspace_id, user_id)
        REFERENCES team_memberships (workspace_id, user_id) DEFERRABLE INITIALLY DEFERRED,
    CONSTRAINT workspace_pit_reports_answers_check CHECK (jsonb_typeof(answers) = 'array'),
    CONSTRAINT workspace_pit_reports_notes_check CHECK (notes IS NULL OR char_length(notes) <= 2000),
    CONSTRAINT workspace_pit_reports_content_check CHECK (notes IS NOT NULL OR answers <> '[]'::jsonb)
);
CREATE INDEX IF NOT EXISTS workspace_pit_reports_team ON workspace_pit_reports (workspace_id, team_number, event_key);
CREATE UNIQUE INDEX IF NOT EXISTS workspace_pit_reports_client
    ON workspace_pit_reports (workspace_id, user_id, client_id) WHERE client_id IS NOT NULL;

CREATE TABLE IF NOT EXISTS workspace_pit_photos (
    id              BIGSERIAL PRIMARY KEY,
    workspace_id    BIGINT      NOT NULL REFERENCES workspaces (id) ON DELETE CASCADE,
    user_id         BIGINT      NOT NULL,
    event_key       TEXT        NOT NULL REFERENCES events (event_key),
    team_number     INT         NOT NULL REFERENCES teams (team_number),
    media_type      TEXT        NOT NULL,
    content         BYTEA       NOT NULL,
    client_id       UUID,
    taken_at        TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    CONSTRAINT workspace_pit_photos_member_fk FOREIGN KEY (workspace_id, user_id)
        REFERENCES team_memberships (workspace_id, user_id) DEFERRABLE INITIALLY DEFERRED,
    CONSTRAINT workspace_pit_photos_type_check CHECK (media_type IN ('image/jpeg', 'image/png', 'image/webp')),
    CONSTRAINT workspace_pit_photos_size_check CHECK (octet_length(content) BETWEEN 1 AND 700000)
);
CREATE INDEX IF NOT EXISTS workspace_pit_photos_team ON workspace_pit_photos (workspace_id, team_number, event_key);
CREATE UNIQUE INDEX IF NOT EXISTS workspace_pit_photos_client
    ON workspace_pit_photos (workspace_id, user_id, client_id) WHERE client_id IS NOT NULL;

-- What another project measured from match video, per team and event; scope 'season' is its whole-season line.
-- Shown on its own with a credit. Never a source of defense or feeding ratings, or of a prediction
-- (data/match_video.py). The untouched file is kept in raw_source_payloads (source 'frcscout').
CREATE TABLE IF NOT EXISTS match_video_stats (
    season              INTEGER          NOT NULL,
    scope               TEXT             NOT NULL,
    team_number         INTEGER          NOT NULL,
    matches             INTEGER          NOT NULL,
    seen_share          DOUBLE PRECISION NOT NULL,
    doubtful_matches    INTEGER          NOT NULL,
    defending_seconds   DOUBLE PRECISION,
    defended_seconds    DOUBLE PRECISION,
    own_zone_share      DOUBLE PRECISION,
    middle_share        DOUBLE PRECISION,
    opponent_zone_share DOUBLE PRECISION,
    distance_m          DOUBLE PRECISION,
    top_speed_m_s       DOUBLE PRECISION,
    raw_payload_id      BIGINT           NOT NULL REFERENCES raw_source_payloads (id),
    measured_at         TIMESTAMPTZ      NOT NULL,
    PRIMARY KEY (scope, season, team_number)
);
