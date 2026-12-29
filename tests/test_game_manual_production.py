"""The game manual system as it runs hosted (2026-11-29): durable storage in PostgreSQL and session write authorization.

Isolated database only (the test-database guard). SYNTHETIC documents (season 2099) and synthetic accounts
(`@manualprod.test.invalid`), cleaned before and after. The GameSpec approval here is an isolated test simulation in a
disposable database copy; it approves nothing real.

What is proven:
- **Durable storage:** every file the pipeline writes is also stored in `stored_artifacts`; a "restart" onto an empty
  disk restores them (PDFs on first read), and everything works from the restored copies; write-once rows are
  immutable and logs append-only in the database itself; a write past the limit, or with the table unusable, stores
  nothing.
- **Session write authorization:** a signed-in administrator writes with no token, and every recorded name is the
  account's; anonymous callers, base members, a missing CSRF header and the token alone are refused.
"""

from __future__ import annotations

import json
import shutil
from pathlib import Path
from typing import Iterator

import psycopg
import pytest
from fastapi.testclient import TestClient

from api import create_app
from data import durable_store as ds
from data import human_inputs as hi
from data import manual_ocr as mo
from data.config import Settings
from database.connection import Database, DatabaseConfig
from tests.test_game_spec_verification import clean_worksheet_spec
from tests.test_live_epa import _isolated_db_name
from tests.test_manual_structure import synthetic_manual
from workspaces import passwords

pytestmark = pytest.mark.skipif(_isolated_db_name() is None, reason="needs an isolated stratai_* database copy")

SEASON = 2099
TOKEN = "synthetic-production-token"
JOIN_CODE, PASSWORD = "sentinel-join-code-2099", "member pass 1"
DOMAIN = "@manualprod.test.invalid"
CSRF = {"X-StratAI-CSRF": "1"}
W = {"X-StratAI-Write-Token": TOKEN}
TEAM_WORKSPACE_SQL = ("INSERT INTO workspaces (team_number, team_name, verification_status, verified_at, verified_by) "
                      "VALUES (11, 'MORT', 'verified', NOW(), 'migration 0015_single_team_auth')")


def _db() -> Database:
    return Database(DatabaseConfig(Settings().database_url))


def _clean(db: Database) -> None:
    with db.cursor() as c:
        c.execute("DELETE FROM game_spec_versions WHERE season = %s", (SEASON,))
        c.execute("DELETE FROM game_manuals WHERE season = %s", (SEASON,))
        c.execute("DELETE FROM workspaces")
        c.execute("DELETE FROM users WHERE email LIKE %s", (f"%{DOMAIN}",))
        c.execute("DELETE FROM auth_attempts")
        c.execute(TEAM_WORKSPACE_SQL)
        # Test cleanup only: the guard trigger forbids deleting write-once rows, by design.
        c.execute("ALTER TABLE stored_artifacts DISABLE TRIGGER stored_artifacts_guard")
        c.execute("DELETE FROM stored_artifacts")
        c.execute("ALTER TABLE stored_artifacts ENABLE TRIGGER stored_artifacts_guard")


@pytest.fixture(autouse=True)
def _environment(monkeypatch) -> Iterator[None]:
    from database.migrate import run_migrations

    run_migrations(Settings())
    monkeypatch.setattr(passwords, "LOG2_N", 10)
    monkeypatch.setattr(passwords, "PARALLELISM", 1)
    monkeypatch.setenv("ENV", "development")
    monkeypatch.setenv("TEAM_JOIN_CODE", JOIN_CODE)
    monkeypatch.setenv("ADMIN_EMAILS", f"ada{DOMAIN}")
    monkeypatch.setenv("ACCESS_POLICY", "members")
    for name in ("TEAM_ADMIN_JOIN_CODE", "AUTH_TRUSTED_PROXY_HOPS", "DEV_OUTBOX_DIR"):
        monkeypatch.delenv(name, raising=False)
    _clean(_db())
    yield
    ds.configure(None)
    _clean(_db())


def _app(tmp_path: Path, store: str = "store", **overrides) -> object:
    return create_app(Settings(artifact_store_dir=str(tmp_path / store), ruleset_approval_record_dir=str(
        tmp_path / f"{store}-records"), **overrides))


def _member(app, who: str) -> TestClient:
    client = TestClient(app, headers=CSRF)
    response = client.post("/auth/signup", json={"full_name": who.title(), "email": f"{who}{DOMAIN}",
                                                 "password": PASSWORD, "join_code": JOIN_CODE})
    assert response.status_code == 201, response.text
    return client


def _upload(client: TestClient, content: bytes, headers: dict | None = None, uploaded_by: str = "Typed Name"):
    return client.post("/human-inputs/game-manuals", headers={**(headers or {}), "Content-Type": "application/pdf"},
                       params={"season": SEASON, "game_name": "SYNTHETICA", "filename": "manual.pdf",
                               "uploaded_by": uploaded_by}, content=content)


def _process(client: TestClient, manual_id: int, headers: dict | None = None) -> None:
    started = client.post(f"/human-inputs/game-manuals/{manual_id}/processing", headers=headers or {},
                          json={"requested_by": "Typed Name"})
    assert started.status_code == 202, started.text
    assert client.get(f"/human-inputs/game-manuals/{manual_id}/processing").json()["status"] == "succeeded"


def _stored() -> dict[str, str]:
    with _db().cursor() as c:
        c.execute("SELECT relpath, kind FROM stored_artifacts ORDER BY relpath")
        return dict(c.fetchall())


# --- durable storage -----------------------------------------------------------------------------------------------


def test_every_file_survives_a_restart_onto_an_empty_disk(tmp_path):
    settings = {"artifact_persistence": "database", "human_inputs_write_token": TOKEN, "access_policy": "open"}
    with TestClient(_app(tmp_path, "first", **settings)) as first:
        uploaded = _upload(first, synthetic_manual(periods=True, image_page="QUOKKA RAMP TOKEN"), W)
        assert uploaded.status_code == 201, uploaded.text
        manual_id = uploaded.json()["manual"]["id"]
        _process(first, manual_id, W)
        sheet = first.get(f"/human-inputs/game-manuals/{manual_id}/game-spec-worksheet").json()
        spec = first.post(f"/human-inputs/seasons/{SEASON}/specs", headers=W, json={
            "spec_json": clean_worksheet_spec(sheet["spec_json"]), "created_by": "x", "manual_id": manual_id}).json()
        report = first.post(f"/human-inputs/specs/{spec['id']}/verification", headers=W,
                            json={"requested_by": "x"}).json()["report"]
        structure = first.get(f"/human-inputs/game-manuals/{manual_id}/structure").json()
        status = first.get("/human-inputs/write-access", headers=W).json()["storage"]
    assert status["persistence"] == "database" and status["durable"] is True and status["stored_bytes"] > 0
    stored = _stored()
    kinds = {Path(key).name if not key.endswith(".pdf") else "manual.pdf": kind for key, kind in stored.items()}
    assert kinds["manual.pdf"] == "write_once" and kinds["extraction.json"] == "write_once"
    assert kinds["structure.json"] == "write_once" and kinds["report.json"] == "write_once"
    assert kinds["attempts.jsonl"] == "append_log" and kinds["runs.jsonl"] == "append_log"
    if mo.engine_available():
        assert kinds["ocr.json"] == "write_once"
    assert not [key for key in stored if key.endswith(("/lock", "/running"))]  # process-local markers never stored

    # A restart: the same database, and the old disk gone (here the cache also moves, so the PDF is found by its
    # stored name, not by the path recorded at upload).
    shutil.rmtree(tmp_path / "first")
    second_dir = tmp_path / "second"
    with TestClient(_app(tmp_path, "second", **settings)) as second:
        assert (second_dir / "manual_processing").exists()  # restored at startup
        assert not list(second_dir.rglob("*.pdf"))  # PDFs are fetched on first read, never all at startup
        again = second.get(f"/human-inputs/game-manuals/{manual_id}/structure").json()
        assert again == structure
        stored_report = second.get(f"/human-inputs/specs/{spec['id']}/verification").json()
        assert stored_report["report"] == report and stored_report["state"] == "machine_verified"
        found = second.get(f"/human-inputs/seasons/{SEASON}/manual-search", params={"q": "WIDGET scored"}).json()
        assert found["answer_status"] == "found"
        pdf = second.get(f"/human-inputs/game-manuals/{manual_id}/file")
        assert pdf.status_code == 200 and pdf.content.startswith(b"%PDF")
        assert len(list(second_dir.rglob("*.pdf"))) == 1  # fetched from the database on that first read
        rerun = second.post(f"/human-inputs/specs/{spec['id']}/verification", headers=W, json={"requested_by": "x"})
        assert rerun.status_code == 200 and rerun.json()["report"] == report  # the same write-once report
    assert ds.active() is None  # the app's store is removed at shutdown


def test_write_once_rows_never_change_and_logs_only_grow_in_the_database_itself():
    db = _db()
    with db.cursor() as c:
        c.execute("INSERT INTO stored_artifacts (relpath, kind, content, sha256, byte_size) VALUES "
                  "('artifacts/x/report.json', 'write_once', 'a', repeat('0', 64), 1), "
                  "('artifacts/x/runs.jsonl', 'append_log', 'one', repeat('1', 64), 3)")
    for statement in ("UPDATE stored_artifacts SET content = 'b', byte_size = 1 WHERE relpath = 'artifacts/x/report.json'",
                      "DELETE FROM stored_artifacts WHERE relpath = 'artifacts/x/report.json'",
                      "UPDATE stored_artifacts SET content = 'two', byte_size = 3 WHERE relpath = 'artifacts/x/runs.jsonl'",
                      "INSERT INTO stored_artifacts (relpath, kind, content, sha256, byte_size) VALUES "
                      "('artifacts/../etc', 'write_once', 'a', repeat('0', 64), 1)"):
        with pytest.raises(psycopg.Error):
            with db.cursor() as c:
                c.execute(statement)
    with db.cursor() as c:  # appending is allowed
        c.execute("UPDATE stored_artifacts SET content = 'one-two', byte_size = 7 WHERE relpath = 'artifacts/x/runs.jsonl'")


def test_a_write_past_the_storage_limit_is_refused_before_anything_is_stored(tmp_path):
    settings = {"artifact_persistence": "database", "human_inputs_write_token": TOKEN, "access_policy": "open",
                "artifact_db_max_bytes": 1000}
    with TestClient(_app(tmp_path, **settings)) as client:
        refused = _upload(client, synthetic_manual(), W)
    assert refused.status_code == 409 and refused.json()["error"]["code"] == "storage_full"
    assert _stored() == {} and hi.list_manuals(_db(), SEASON) == []
    assert not list((tmp_path / "store").rglob("*.pdf"))


def test_writes_are_refused_when_the_durable_table_cannot_be_used(tmp_path):
    class Broken:
        def cursor(self):
            raise psycopg.OperationalError("relation \"stored_artifacts\" does not exist")

    store = ds.DurableStore(Broken(), {"artifacts": tmp_path}, 10_000)
    assert store.check_ready() is False and store.unavailable
    (tmp_path / "a.json").write_text("{}", encoding="utf-8")
    with pytest.raises(ds.StorageError) as caught:
        store.persist(tmp_path / "a.json")
    assert caught.value.code == "storage_unavailable"


def test_a_restored_file_is_checked_against_its_sha256(tmp_path):
    with _db().cursor() as c:
        c.execute("INSERT INTO stored_artifacts (relpath, kind, content, sha256, byte_size) VALUES "
                  "('artifacts/x/structure.json', 'write_once', 'tampered', repeat('0', 64), 8)")
    store = ds.DurableStore(_db(), {"artifacts": tmp_path}, 10_000)
    with pytest.raises(ds.StorageError) as caught:
        store.restore()
    assert caught.value.code == "storage_integrity" and not (tmp_path / "x" / "structure.json").exists()


# --- session write authorization -----------------------------------------------------------------------------------


def test_a_signed_in_administrator_writes_without_a_token_and_every_name_is_the_accounts(tmp_path):
    app = _app(tmp_path, human_inputs_write_auth="session")
    with TestClient(app):
        ada = _member(app, "ada")  # an administrator (ADMIN_EMAILS)
        access = ada.get("/human-inputs/write-access").json()
        assert access == {**access, "auth_mode": "session", "writes_enabled": True, "token_accepted": True,
                          "actor": "Ada"}
        uploaded = _upload(ada, synthetic_manual(periods=True), uploaded_by="Somebody Else")
        assert uploaded.status_code == 201, uploaded.text
        manual = uploaded.json()["manual"]
        assert manual["uploaded_by"] == "Ada"  # the account's name, not the one typed
        _process(ada, manual["id"])
        sheet = ada.get(f"/human-inputs/game-manuals/{manual['id']}/game-spec-worksheet").json()
        spec = ada.post(f"/human-inputs/seasons/{SEASON}/specs", json={
            "spec_json": clean_worksheet_spec(sheet["spec_json"]), "created_by": "Mallory", "manual_id": manual["id"]})
        assert spec.status_code == 201 and spec.json()["created_by"] == "Ada"
        spec_id = spec.json()["id"]
        verified = ada.post(f"/human-inputs/specs/{spec_id}/verification", json={"requested_by": "Mallory"})
        assert verified.status_code == 200
        assert ada.post(f"/human-inputs/specs/{spec_id}/submit").status_code == 200
        # Isolated simulation of a reviewer's approval (SYNTHETIC season 2099, disposable database copy).
        reviewed = ada.post(f"/human-inputs/specs/{spec_id}/review",
                            json={"reviewer": "Mallory", "approve": True, "note": ""})
        assert reviewed.status_code == 200 and reviewed.json()["reviewed_by"] == "Ada"
    runs = next((tmp_path / "store" / "gamespec_verification").rglob("runs.jsonl")).read_text(encoding="utf-8")
    assert json.loads(runs.splitlines()[-1])["requested_by"] == "Ada"


def test_session_writes_refuse_anonymous_callers_base_members_a_missing_csrf_header_and_the_token_alone(tmp_path):
    app = _app(tmp_path, human_inputs_write_auth="session", human_inputs_write_token=TOKEN)
    with TestClient(app):
        anonymous = _upload(TestClient(app, headers=CSRF), synthetic_manual())
        assert anonymous.status_code == 401 and anonymous.json()["error"]["code"] == "not_authenticated"
        token_only = _upload(TestClient(app, headers=CSRF), synthetic_manual(), W)
        assert token_only.status_code == 401  # under the session mode the token never stands in for an account
        bob = _member(app, "bob")  # a base member
        refused = _upload(bob, synthetic_manual())
        assert refused.status_code == 403 and refused.json()["error"]["code"] == "permission_denied"
        ada = _member(app, "ada")
        del ada.headers["X-StratAI-CSRF"]
        no_csrf = _upload(ada, synthetic_manual())
        assert no_csrf.status_code == 403 and no_csrf.json()["error"]["code"] == "csrf_check_failed"
    assert hi.list_manuals(_db(), SEASON) == []


def test_session_and_token_mode_needs_both(tmp_path):
    app = _app(tmp_path, human_inputs_write_auth="session_and_token", human_inputs_write_token=TOKEN)
    with TestClient(app):
        ada = _member(app, "ada")
        assert ada.get("/human-inputs/write-access").json()["token_accepted"] is False
        refused = _upload(ada, synthetic_manual())
        assert refused.status_code == 403 and refused.json()["error"]["code"] == "write_not_authorized"
        assert ada.get("/human-inputs/write-access", headers=W).json()["token_accepted"] is True
        accepted = _upload(ada, synthetic_manual(), W, uploaded_by="Somebody Else")
        assert accepted.status_code == 201 and accepted.json()["manual"]["uploaded_by"] == "Ada"


def test_session_write_authorization_needs_the_members_policy(tmp_path):
    app = _app(tmp_path, human_inputs_write_auth="session", access_policy="open")
    with TestClient(app) as client:
        refused = _upload(client, synthetic_manual())
        assert refused.status_code == 403 and refused.json()["error"]["code"] == "writes_disabled"
        assert client.get("/human-inputs/write-access").json()["writes_enabled"] is False


# --- the deployment helper (scripts/check_manual_system.py) --------------------------------------------------------


class _ScriptedDatabase:
    """A stand-in database for the migration helper: answers its two queries from `applied`, records any SQL run."""

    def __init__(self, applied: list[str], tracked: bool = True) -> None:
        self.applied, self.tracked, self.executed = applied, tracked, []

    def cursor(self):
        database = self

        class Cursor:
            def __enter__(self):
                return self

            def __exit__(self, *exc):
                return False

            def execute(self, sql, params=None):
                database.executed.append(sql)
                self._last = sql

            def fetchone(self):
                return (database.tracked,)

            def fetchall(self):
                return [(name,) for name in database.applied]

        return Cursor()


def test_the_0017_helper_refuses_unless_every_earlier_migration_is_recorded(monkeypatch):
    from scripts import check_manual_system as cms

    earlier = sorted(p.name for p in cms.MIGRATIONS_DIR.glob("*.sql") if p.name < cms.TARGET)
    for applied, tracked in ((earlier[:-2], True), ([], False)):  # 0015 and 0016 missing; no tracking table at all
        fake = _ScriptedDatabase(applied, tracked)
        monkeypatch.setattr(cms, "Database", lambda *_args, **_kw: fake)
        with pytest.raises(SystemExit):
            cms.apply_0017(Settings())
        assert not [sql for sql in fake.executed if "CREATE TABLE" in sql]  # nothing applied
    done = _ScriptedDatabase([*earlier, cms.TARGET])
    monkeypatch.setattr(cms, "Database", lambda *_args, **_kw: done)
    assert cms.apply_0017(Settings()).endswith("nothing changed")
    ready = _ScriptedDatabase(earlier)
    monkeypatch.setattr(cms, "Database", lambda *_args, **_kw: ready)
    assert cms.apply_0017(Settings()) == f"{cms.TARGET} applied"
    assert any("CREATE TABLE IF NOT EXISTS stored_artifacts" in sql for sql in ready.executed)


def test_the_0018_helper_applies_only_0018_and_only_after_0017(monkeypatch):
    from scripts import check_manual_system as cms

    earlier = sorted(p.name for p in cms.MIGRATIONS_DIR.glob("*.sql") if p.name < cms.TARGET_0018)
    for applied in (earlier[:-1], [m for m in earlier if not m.startswith("0015")]):  # 0017 missing; 0015 missing
        fake = _ScriptedDatabase(applied)
        monkeypatch.setattr(cms, "Database", lambda *_args, **_kw: fake)
        with pytest.raises(SystemExit):
            cms.apply_0018(Settings())
        assert not [sql for sql in fake.executed if "INDEX" in sql or "DELETE" in sql]  # nothing applied
    ready = _ScriptedDatabase(earlier)
    monkeypatch.setattr(cms, "Database", lambda *_args, **_kw: ready)
    assert cms.apply_0018(Settings()) == f"{cms.TARGET_0018} applied"
    assert any("DROP INDEX IF EXISTS idx_raw_source_dedup" in sql for sql in ready.executed)
    assert not [sql for sql in ready.executed if "DELETE FROM" in sql or "stored_artifacts (" in sql]


def test_the_0019_helper_needs_everything_but_0018(monkeypatch):
    """0019 goes on before its code is live and 0018 after, so 0019 must not wait for 0018."""
    from scripts import check_manual_system as cms

    earlier = sorted(p.name for p in cms.MIGRATIONS_DIR.glob("*.sql") if p.name < cms.TARGET_0018)
    lacking = _ScriptedDatabase(earlier[:-1])
    monkeypatch.setattr(cms, "Database", lambda *_args, **_kw: lacking)
    with pytest.raises(SystemExit):
        cms.apply_0019(Settings())
    ready = _ScriptedDatabase(earlier)
    monkeypatch.setattr(cms, "Database", lambda *_args, **_kw: ready)
    assert cms.apply_0019(Settings()) == f"{cms.TARGET_0019} applied"
    assert not [sql for sql in ready.executed if "DELETE FROM" in sql or "idx_raw_source" in sql]


def test_a_production_server_without_durable_storage_refuses_to_store_manual_files(tmp_path):
    app = _app(tmp_path, env="production", human_inputs_write_token=TOKEN, access_policy="open",
               human_inputs_write_auth="token")
    with TestClient(app) as client:
        refused = _upload(client, synthetic_manual(), W)
        assert refused.status_code == 409 and refused.json()["error"]["code"] == "storage_unavailable"
        storage = client.get("/human-inputs/write-access", headers=W).json()["storage"]
        assert storage["durable"] is False and "ARTIFACT_PERSISTENCE=database" in storage["problem"]
    assert hi.list_manuals(_db(), SEASON) == [] and not list((tmp_path / "store").rglob("*.pdf"))
