-- A payload can legitimately return to an earlier version: TBA corrects a score, then corrects it back. The unique
-- index on the checksum (0004) made the third fetch a "duplicate", so the superseded version stayed current and the
-- wrong score was served permanently (audit 2026-12-28). RawPayloadWriter now compares with the current version only,
-- under its per-object advisory lock, so the same checksum may appear more than once in an object's history.
-- Changes no row. Deploy the matching code first: the earlier writer's ON CONFLICT needs the old unique index.
CREATE INDEX IF NOT EXISTS idx_raw_source_versions ON raw_source_payloads (source, source_object_type, source_object_id, payload_checksum);
DROP INDEX IF EXISTS idx_raw_source_dedup;
