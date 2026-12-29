"""What Team 11's strategy and drive people do at an event: look at the next match, plan it, and draft."""

from __future__ import annotations

import random
from datetime import timedelta
from typing import Any

from scripts.season_sim import run
from scripts.season_sim.game import OUR_TEAM, Event, Match, Season


def prepare(people: dict[str, Any], event: Event, matches: list[Match]) -> None:
    """The strategy team reads the report and briefing; the drive team opens the plan, which is all its role may see."""
    for match in matches:
        coach, strategist = people["coach"], people["strategist"]
        report = strategist.call("GET", f"/matches/{match.key}/pre-match-report", expect=(200, 422))
        briefing = strategist.http.get(f"/matches/{match.key}/briefing")
        side = "red" if OUR_TEAM in match.red else "blue"
        plan = coach.http.post(f"/strategy/matches/{match.key}/recommend", json={"side": side})
        body = plan.json()
        run.record("our_match", match=match.key, side=side, report=sorted(report)[:12], briefing=briefing.status_code,
                   strategy=plan.status_code, code=body.get("error", {}).get("code"), planned=body.get("recommended") is not None,
                   reasons=sorted({r.split(":")[0] + ":" + r.split(":")[-1] for r in body.get("unavailable_reasons") or []}))


def draft(people: dict[str, Any], season: Season, event: Event) -> None:
    """Record the real selection as it happens; at each of our own turns, ask for advice first."""
    strategist = people["strategist"]
    run.update(strategist, event)
    path = "/workspace/alliance-selection/drafts"
    started = strategist.call("POST", path, json={"event_key": event.key}, expect=(200, 201, 409, 422))
    if "error" in started:
        run.record("draft", event=event.key, error=started["error"])
        return
    path += f"/{started['record_id']}"
    run.record("draft", event=event.key, setup=str({k: v for k, v in started.items() if k not in ("history", "log")})[:900])
    ours = next((n for n, a in enumerate(event.alliances, start=1) if OUR_TEAM in a), None)
    rng = random.Random(f"{season.seed}:draft:{event.key}")
    taken: set[int] = set()
    for n, (seed, team, kind) in enumerate(event.picks):
        run.go_to(run.now() + timedelta(seconds=20))
        if n in (9, 12, 18) or (ours == seed and kind == "pick"):
            advice = strategist.call("GET", f"{path}/recommendations")
            run.record("advice", event=event.key, turn=n, seed=seed, actual=team, taken=sorted(taken), advice=advice and {
                k: advice.get(k) for k in ("status", "withheld", "source", "primary", "backups", "timing_ms")})
        if n == 5:  # someone types the wrong team and undoes it
            wrong = next(t for t in rng.sample(event.teams, len(event.teams)) if t not in taken and t != team)
            strategist.call("POST", f"{path}/actions", json={"type": "pick", "seed": seed, "team_number": wrong}, expect=(200, 409, 422))
            strategist.call("POST", f"{path}/undo", json={}, expect=(200, 409))
        out = strategist.call("POST", f"{path}/actions", json={"type": kind, "seed": seed, "team_number": team})
        if out and "error" in out:
            run.record("draft_refused", event=event.key, seed=seed, team=team, kind=kind, error=out["error"])
        if kind != "decline":
            taken.add(team)
    final = strategist.call("GET", path)
    run.record("draft_done", event=event.key, body=str(final)[:1500])
    strategist.call("POST", f"{path}/close", json={})
