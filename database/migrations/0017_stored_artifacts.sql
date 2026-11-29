-- 0017: stored_artifacts, the durable copy of the game manual system's files (data/durable_store.py, 2026-11-29).
-- The hosted API's filesystem is ephemeral (Render free plan), so with ARTIFACT_PERSISTENCE=database every write-once
-- file (uploaded PDFs, processing ledgers, structures, OCR records, verification reports, ruleset approval records)
-- is also kept here. Additive: creates one table and its triggers; changes no existing row or table.

CREATE TABLE IF NOT EXISTS stored_artifacts (
    relpath     TEXT PRIMARY KEY CHECK (relpath ~ '^[a-z_]+/[^/]' AND relpath !~ '(^|/)\.\.(/|$)'),
    kind        TEXT NOT NULL CHECK (kind IN ('write_once', 'append_log', 'replaceable')),
    content     BYTEA NOT NULL,
    sha256      TEXT NOT NULL CHECK (sha256 ~ '^[0-9a-f]{64}$'),
    byte_size   BIGINT NOT NULL CHECK (byte_size >= 0),
    created_at  TIMESTAMPTZ NOT NULL DEFAULT now(),
    updated_at  TIMESTAMPTZ NOT NULL DEFAULT now(),
    CHECK (byte_size = octet_length(content))
);

-- A write-once row never changes and is never deleted; a log row only grows (its new content starts with the old);
-- a row never changes kind.
CREATE OR REPLACE FUNCTION stored_artifacts_guard() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
    IF TG_OP = 'DELETE' THEN
        IF OLD.kind <> 'replaceable' THEN
            RAISE EXCEPTION 'stored_artifacts: % is %, never deleted', OLD.relpath, OLD.kind;
        END IF;
        RETURN OLD;
    END IF;
    IF NEW.kind <> OLD.kind OR NEW.relpath <> OLD.relpath THEN
        RAISE EXCEPTION 'stored_artifacts: % may not change kind or path', OLD.relpath;
    END IF;
    IF OLD.kind = 'write_once' AND (NEW.content <> OLD.content OR NEW.sha256 <> OLD.sha256) THEN
        RAISE EXCEPTION 'stored_artifacts: % is write-once', OLD.relpath;
    END IF;
    IF OLD.kind = 'append_log' AND substring(NEW.content FROM 1 FOR octet_length(OLD.content)) <> OLD.content THEN
        RAISE EXCEPTION 'stored_artifacts: % is append-only', OLD.relpath;
    END IF;
    RETURN NEW;
END;
$$;

DROP TRIGGER IF EXISTS stored_artifacts_guard ON stored_artifacts;
CREATE TRIGGER stored_artifacts_guard BEFORE UPDATE OR DELETE ON stored_artifacts
    FOR EACH ROW EXECUTE FUNCTION stored_artifacts_guard();
