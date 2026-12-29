"""Check (read-only) and prepare a deployment of the game manual system (2026-11-29).

    python -m scripts.check_manual_system                      # report; exit 1 if a production requirement fails
    python -m scripts.check_manual_system --apply-0017         # apply migration 0017 alone (refuses unless safe)
    python -m scripts.check_manual_system --apply-0019         # apply migration 0019 alone (before its code is live)
    python -m scripts.check_manual_system --apply-0018         # apply migration 0018 alone (after its code is live)

Run it where the API runs (the Render Shell for `stratai-api`), so it checks the real environment: the installed OCR
engine and model, pypdfium2, the configured write authorization and storage, and the database.

**The report is read-only.** Its database queries run in a READ ONLY transaction; it prints no secret (a token or
connection string is reported only as set or unset).

**`--apply-0017` applies exactly one migration**, `0017_stored_artifacts.sql` (additive: one table and its triggers).
`database/migrate.py` would apply every migration not recorded as applied, and 0015 deletes every account, so this
refuses unless every earlier migration (0001-0016) is already recorded in `migrations_applied`. It changes nothing
else, and nothing when 0017 is already recorded. Take a backup first (docs/DEPLOYMENT.md, "Backups").

**`--apply-0018` applies exactly `0018_raw_payload_reversions.sql`** (an index change; no row changes) with the same
guard, so it needs 0001-0017. Run it only after the code that contains it is deployed: earlier code cannot store any
new source data once the old unique index is gone.

**`--apply-0019` applies exactly `0019_scouting_forms_and_pits.sql`** (new tables and columns, for scouting and the match-video section; no row changes). Its code
needs it, so run it before that code goes live. It needs 0001-0017 recorded but not 0018, which comes after the deploy.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import sys
from typing import Any

from data import manual_ocr as mo
from data.config import Settings
from database.connection import Database, DatabaseConfig
from database.migrate import MIGRATIONS_DIR

TARGET = "0017_stored_artifacts.sql"
TARGET_0018 = "0018_raw_payload_reversions.sql"
TARGET_0019 = "0019_scouting_forms_and_pits.sql"


def _engine() -> dict[str, Any]:
    out: dict[str, Any] = {}
    try:
        import tesserocr

        out["tesserocr"] = tesserocr.tesseract_version().split()[1]
    except Exception as exc:  # noqa: BLE001
        out["tesserocr"] = f"missing ({type(exc).__name__})"
    model = mo.TESSDATA_DIR / "eng.traineddata"
    out["model_pinned"] = model.exists() and hashlib.sha256(model.read_bytes()).hexdigest() == mo.TESSDATA_SHA256
    out["ocr_engine_available"] = mo.engine_available()
    try:
        import pypdfium2  # noqa: F401

        out["pypdfium2"] = True
    except ImportError:
        out["pypdfium2"] = False
    return out


def _database(settings: Settings) -> dict[str, Any]:
    database = Database(DatabaseConfig(settings.database_url))
    with database.connection() as connection:
        connection.read_only = True
        with connection.cursor() as cursor:
            cursor.execute("SELECT current_database()")
            name = cursor.fetchone()[0]
            cursor.execute("SELECT to_regclass('public.migrations_applied') IS NOT NULL")
            tracked = cursor.fetchone()[0]
            applied: list[str] = []
            if tracked:
                cursor.execute("SELECT migration_file FROM migrations_applied ORDER BY migration_file")
                applied = [r[0] for r in cursor.fetchall()]
            cursor.execute("SELECT to_regclass('public.stored_artifacts') IS NOT NULL")
            table = cursor.fetchone()[0]
            stored = None
            if table:
                cursor.execute("SELECT count(*), COALESCE(sum(byte_size), 0) FROM stored_artifacts")
                count, size = cursor.fetchone()
                stored = {"files": count, "bytes": int(size)}
            cursor.execute("SELECT pg_database_size(current_database())")
            database_bytes = cursor.fetchone()[0]
    on_disk = sorted(p.name for p in MIGRATIONS_DIR.glob("*.sql"))
    return {"database": name, "migrations_on_disk": len(on_disk),
            "migrations_not_recorded": [m for m in on_disk if m not in applied],
            "stored_artifacts_table": table, "stored": stored, "database_bytes": database_bytes}


def report(settings: Settings) -> tuple[dict[str, Any], list[str]]:
    problems: list[str] = []
    result: dict[str, Any] = {
        "access_policy": settings.access_policy,
        "write_auth": settings.human_inputs_write_auth,
        "write_token": "set" if settings.human_inputs_write_token else "unset",
        "artifact_persistence": settings.artifact_persistence,
        "artifact_store_dir": settings.artifact_store_dir,
        "artifact_db_max_bytes": settings.artifact_db_max_bytes,
        "manual_ocr_budget_seconds": settings.manual_ocr_budget_seconds,
        "engine": _engine(),
    }
    try:
        result["db"] = _database(settings)
    except Exception as exc:  # noqa: BLE001 -- reported, never raised
        result["db"] = {"error": f"{type(exc).__name__}: {str(exc).splitlines()[0][:200]}"}
        problems.append("the database could not be read")
    if not result["engine"]["ocr_engine_available"]:
        problems.append("no OCR engine: install requirements.txt (tesserocr) and keep deploy/tessdata")
    if not result["engine"]["pypdfium2"]:
        problems.append("pypdfium2 is not installed: the character-position pass and OCR rendering are off")
    if settings.human_inputs_write_auth == "token" and settings.env == "production":
        problems.append("production writes use the shared token: set HUMAN_INPUTS_WRITE_AUTH=session")
    if settings.human_inputs_write_auth != "token" and settings.access_policy != "members":
        problems.append("session write authorization needs ACCESS_POLICY=members")
    db = result["db"]
    if settings.artifact_persistence == "database" and isinstance(db, dict) and not db.get("stored_artifacts_table"):
        problems.append(f"ARTIFACT_PERSISTENCE=database but {TARGET} is not applied: manual writes are refused")
    if settings.artifact_persistence != "database" and settings.env == "production":
        problems.append("production keeps manual files on local disk only: set ARTIFACT_PERSISTENCE=database")
    return result, problems


def apply_0017(settings: Settings) -> str:
    """Apply 0017 alone, only when 0001-0016 are all recorded (see the module docstring)."""
    return _apply_alone(settings, TARGET)


def apply_0018(settings: Settings) -> str:
    """Apply 0018 alone, only when 0001-0017 are all recorded, and only after its code is deployed."""
    return _apply_alone(settings, TARGET_0018)


def apply_0019(settings: Settings) -> str:
    """Apply 0019 alone, only when 0001-0017 are all recorded; it does not depend on 0018 (see the docstring)."""
    return _apply_alone(settings, TARGET_0019, independent_of=(TARGET_0018,))


def _apply_alone(settings: Settings, target: str, independent_of: tuple[str, ...] = ()) -> str:
    """Apply one migration, refusing unless every earlier one it depends on is recorded."""
    database = Database(DatabaseConfig(settings.database_url))
    earlier = sorted(p.name for p in MIGRATIONS_DIR.glob("*.sql") if p.name < target and p.name not in independent_of)
    with database.cursor() as cursor:
        cursor.execute("SELECT to_regclass('public.migrations_applied') IS NOT NULL")
        if not cursor.fetchone()[0]:
            raise SystemExit("refusing: this database has no migrations_applied table, so which migrations it has is "
                             "unknown")
        cursor.execute("SELECT migration_file FROM migrations_applied")
        applied = {r[0] for r in cursor.fetchall()}
        if target in applied:
            return f"{target} is already applied: nothing changed"
        missing = [m for m in earlier if m not in applied]
        if missing:
            raise SystemExit(f"refusing: earlier migrations are not recorded as applied ({', '.join(missing)}); "
                             "applying them could delete data (0015 deletes every account). Resolve that first.")
        cursor.execute((MIGRATIONS_DIR / target).read_text(encoding="utf-8"))
        cursor.execute("INSERT INTO migrations_applied (migration_file) VALUES (%s)", (target,))
    return f"{target} applied"


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("--apply-0017", action="store_true", help="apply migration 0017 alone (refuses unless safe)")
    parser.add_argument("--apply-0018", action="store_true",
                        help="apply migration 0018 alone (refuses unless safe); only after its code is deployed")
    parser.add_argument("--apply-0019", action="store_true",
                        help="apply migration 0019 alone (refuses unless safe); before its code is deployed")
    args = parser.parse_args(argv)
    settings = Settings()
    if args.apply_0017:
        print(apply_0017(settings))
    if args.apply_0018:
        print(apply_0018(settings))
    if args.apply_0019:
        print(apply_0019(settings))
    result, problems = report(settings)
    print(json.dumps({**result, "problems": problems, "ok": not problems}, indent=1, default=str))
    return 0 if not problems else 1


if __name__ == "__main__":
    sys.exit(main())
