"""Hosting on Firebase + Cloud Run (docs/DEPLOYMENT.md section 7): the /api prefix, the one cookie name Firebase Hosting
forwards, and settings that agree with render.yaml. Needs no database."""

from __future__ import annotations

import json
import re
from pathlib import Path

import pytest
from fastapi import Response
from fastapi.testclient import TestClient
from pydantic import ValidationError

from api import create_app
from api.session import clear_session_cookie, set_session_cookie
from data.config import Settings

ROOT = Path(__file__).resolve().parents[1]
CLOUD = ROOT / "deploy" / "cloud_run"
SECRETS = {"DATABASE_URL", "TEAM_JOIN_CODE", "TEAM_ADMIN_JOIN_CODE", "ADMIN_EMAILS", "BREVO_API_KEY", "SMTP_PASSWORD",
           "SMTP_USERNAME", "SMTP_FROM", "SMTP_HOST", "HUMAN_INPUTS_WRITE_TOKEN", "ANTHROPIC_API_KEY", "TBA_API_KEY"}


def cloud_env() -> dict[str, str]:
    return dict(re.findall(r'^([A-Z0-9_]+): "([^"]*)"$', (CLOUD / "env.yaml").read_text(encoding="utf-8"), re.MULTILINE))


def render_env() -> dict[str, str]:
    """render.yaml's literal values, allowing a comment after the key."""
    text = (ROOT / "render.yaml").read_text(encoding="utf-8")
    return dict(re.findall(r'- key: (\S+)[^\n]*\n\s+value: "?([^"\n]+)"?', text))


@pytest.fixture
def client():
    with TestClient(create_app(Settings(strip_path_prefix="/api"))) as c:
        yield c


def test_the_prefix_is_removed_and_probes_without_it_still_work(client):
    assert client.get("/api/health").status_code == client.get("/health").status_code == 200


@pytest.mark.parametrize("path", ["/apiary", "/apihealth", "/api/api/health", "/api", "/api/"])
def test_only_one_whole_segment_is_removed(client, path):
    assert client.get(path).status_code == 404


def test_other_hosts_are_unchanged():
    with TestClient(create_app(Settings())) as client:
        assert client.get("/api/health").status_code == 404
    assert Settings().session_cookie_name == "stratai_session"


@pytest.mark.parametrize("bad", ["api", "/api/", "/a/b", "/"])
def test_a_malformed_prefix_is_refused(bad):
    with pytest.raises(ValidationError):
        Settings(strip_path_prefix=bad)


def test_the_session_cookie_uses_the_configured_name(monkeypatch):
    settings = Settings(session_cookie_name="__session", env="production", artifact_persistence="database")
    response = Response()
    set_session_cookie(response, "tok", settings)
    cookie = response.headers["set-cookie"]
    assert cookie.startswith("__session=tok;") and "HttpOnly" in cookie and "Secure" in cookie
    cleared = Response()
    clear_session_cookie(cleared, settings)
    assert cleared.headers["set-cookie"].startswith('__session="";')

    seen: list = []
    monkeypatch.setattr("api.session.resolve_session", lambda _db, token, _settings: seen.append(token))
    app = create_app(Settings(session_cookie_name="__session", access_policy="members"))
    for name in ("__session", "stratai_session"):
        TestClient(app, cookies={name: "tok"}).get("/events", params={"season": 2026})
    assert seen == ["tok", None]  # a cookie under any other name is ignored


def test_cloud_run_settings_match_render_and_hold_no_secret():
    cloud, render = cloud_env(), render_env()
    render.pop("PYTHON_VERSION")  # the Dockerfile's base image
    assert len(render) > 15 and {k: cloud.get(k) for k in render} == render
    assert set(cloud) - set(render) == {"STRIP_PATH_PREFIX", "SESSION_COOKIE_NAME", "SMTP_PORT"}
    assert (cloud["STRIP_PATH_PREFIX"], cloud["SESSION_COOKIE_NAME"]) == ("/api", "__session")
    assert not SECRETS & set(cloud)
    assert "@" not in (CLOUD / "env.yaml").read_text(encoding="utf-8")


def test_both_hosts_send_the_same_browser_protections():
    vercel = json.loads((ROOT / "frontend" / "vercel.json").read_text(encoding="utf-8"))["headers"][0]["headers"]
    firebase = json.loads((ROOT / "firebase.json").read_text(encoding="utf-8"))["hosting"]["headers"][0]["headers"]
    assert {"key": "X-Frame-Options", "value": "DENY"} in vercel
    assert [h for h in firebase if h["key"] != "Cache-Control"] == vercel


def test_firebase_sends_the_api_to_the_service_the_script_deploys_and_only_touches_its_own_site():
    hosting = json.loads((ROOT / "firebase.json").read_text(encoding="utf-8"))["hosting"]
    common = (CLOUD / "common.sh").read_text(encoding="utf-8")
    api, page = hosting["rewrites"]  # the first match wins, so the API must come first
    assert api["source"] == "/api/**" and page["destination"] == "/index.html"
    assert f"SERVICE={api['run']['serviceId']}\n" in common and f"REGION={api['run']['region']} " in common
    assert hosting["target"] == "stratai"
    assert "--only hosting:stratai\n" in (CLOUD / "deploy_web.sh").read_text(encoding="utf-8")
