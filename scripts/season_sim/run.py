"""Play a whole FAKE 2027 season through the real app, as Team 11 would live it. Test databases only.

It needs a PostgreSQL and the two programs of scripts/season_sim/servers.py running under libfaketime with one clock
file (docs/season_simulation.md has the exact commands). It moves the clock, and talks to the app only over HTTP.

    python -m scripts.season_sim.run kickoff | season | EVENT_KEY ...

Every answer's status is counted; each result is appended to STATE_DIR/results.jsonl. The robots' secret types
are used here only to act as the scouts who watch them, and in scripts/season_sim/score.py to mark the app's answers.
"""

from __future__ import annotations

import base64
import json
import os
import random
import sys
import time
import uuid
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any

import httpx

from scripts.season_sim.game import EASTERN, GAME, LABEL, OUR_TEAM, SEASON, TRELLIS, Event, Match, Robot, Season
from scripts.season_sim.servers import load

APP = os.environ.get("SIM_APP", "http://127.0.0.1:8301")
CLOCK = Path(os.environ.get("SIM_CLOCK", "/var/tmp/simpg/clock"))
STATE = Path(os.environ.get("SIM_STATE", "."))
PASSWORD = "correct-horse-1"  # accounts that exist only in the throwaway simulation database
SCOUTS = [f"scout{n}" for n in range(1, 7)]
PEOPLE = {"admin": "admin", "mentor": "admin", "strategist": "strategy", "coach": "drive", "newbie": "base",
          **dict.fromkeys(SCOUTS, "scout")}
WATCHED = [f"{SEASON}sim2", f"{SEASON}sim4", f"{SEASON}simcmp"]
KICKOFF = datetime(SEASON, 1, 9, 12, 30, tzinfo=EASTERN)


def now() -> datetime:
    """The simulation's time."""
    return datetime.now(timezone.utc) + timedelta(seconds=int(CLOCK.read_text()))


def go_to(when: datetime) -> None:
    """Move every program's clock to `when`; never backwards."""
    if when > now():
        CLOCK.write_text(f"+{int(when.timestamp() - time.time())}\n")


def record(kind: str, **fields: Any) -> None:
    with (STATE / "results.jsonl").open("a") as file:
        file.write(json.dumps({"kind": kind, "at": now().isoformat(timespec="seconds"), **fields}, default=str) + "\n")


class Person:
    """One signed-in member of the team."""

    def __init__(self, name: str) -> None:
        self.name = name
        self.http = httpx.Client(base_url=APP, timeout=120, headers={
            "X-StratAI-CSRF": "1", "X-Forwarded-For": f"10.9.0.{1 + list(PEOPLE).index(name)}"})

    def call(self, method: str, path: str, *, expect: tuple[int, ...] = (200, 201), **kwargs: Any) -> Any:
        """The answer's body. An answer outside `expect` is recorded as a problem, and a 5xx always is."""
        started = time.monotonic()
        reply = self.http.request(method, path, **kwargs)
        # The production site's cookie is Secure; this is plain http on one machine, so it is sent by hand.
        for cookie in reply.headers.get_list("set-cookie"):
            name, value = cookie.split(";")[0].split("=", 1)
            self.http.headers["Cookie"] = f"{name}={value}"
        seconds = time.monotonic() - started
        body = reply.json() if reply.headers.get("content-type", "").startswith("application/json") else None
        if reply.status_code not in expect:
            record("problem", who=self.name, method=method, path=path, status=reply.status_code,
                   body=str(body)[:400])
        if seconds > 5:
            record("slow", path=path, seconds=round(seconds, 1))
        return body

    def enter(self) -> "Person":
        email = f"{self.name}@sim.example.org"
        reply = self.http.post("/auth/login", json={"email": email, "password": PASSWORD})
        if reply.status_code != 200:
            code = os.environ["TEAM_ADMIN_JOIN_CODE" if PEOPLE[self.name] == "admin" else "TEAM_JOIN_CODE"]
            self.call("POST", "/auth/signup", json={"full_name": f"{LABEL} {self.name}", "email": email, "password": PASSWORD,
                                                    "join_code": code})
        else:
            for cookie in reply.headers.get_list("set-cookie"):
                self.http.headers["Cookie"] = cookie.split(";")[0]
        return self


def team() -> dict[str, Person]:
    people = {name: Person(name).enter() for name in PEOPLE}
    members = people["admin"].call("GET", "/workspace/members")
    for member in members if isinstance(members, list) else members["members"]:
        role = PEOPLE.get(member["email"].split("@")[0])
        if role and member["role"] != role:
            people["admin"].call("POST", f"/workspace/members/{member['membership_id']}/role", json={"role": role})
    return people


# --- kickoff day ---------------------------------------------------------------------------------------------------------


def kickoff() -> None:
    from scripts.season_sim.manual import build

    go_to(KICKOFF)
    people = team()
    admin, mentor = people["admin"], people["mentor"]
    admin.call("GET", "/events", params={"season": SEASON})  # the app fetches the new season's events by itself
    pdf = build()
    manual = admin.call("POST", "/human-inputs/game-manuals", content=pdf, headers={"Content-Type": "application/pdf"},
                        params={"season": SEASON, "game_name": GAME, "filename": "fake.pdf", "uploaded_by": "admin"})["manual"]
    path = f"/human-inputs/game-manuals/{manual['id']}"
    admin.call("POST", f"{path}/processing", json={"requested_by": "admin"}, expect=(200, 201, 202))
    for _ in range(60):
        status = admin.call("GET", f"{path}/processing")
        if status["status"] in ("succeeded", "failed", "needs_resolution"):
            break
        time.sleep(1)
    record("manual", status=status["status"])
    admin.call("POST", f"{path}/structure", json={"requested_by": "admin"}, expect=(200, 201, 202))
    rules = admin.call("GET", f"{path}/rules")
    tables = admin.call("GET", f"{path}/scoring-tables")
    record("manual_read", rules=len(rules["rules"]), rows=sum(len(t["rows"]) for t in tables["tables"]))
    for question in ("pin", "how many points is the trellis worth", "G302", "decline an invitation", "bloom", "human player"):
        found = admin.call("GET", f"/human-inputs/seasons/{SEASON}/manual-search", params={"q": question})
        record("manual_search", question=question, answer=str(found["results"][:1])[:600])

    # A person checks the worksheet against the manual and enters what a table cannot show.
    spec = admin.call("GET", f"{path}/game-spec-worksheet")["spec_json"]
    kinds = {"LEAVE": "leave", "SPORE": "score_piece", "SEED": "place_piece", "TRELLIS": "climb"}
    for action in spec["scoring_actions"]:
        word = action["name"].split()[0]
        action.update(unit="one", action_type=kinds[word], manual_section="Table 6-2")
        if word == "TRELLIS":
            action["period"] = "endgame"
    for rule in spec["ranking_point_rules"]:
        rule["manual_section"] = "Table 6-2"
    spec["match_length"] = {"auto_seconds": 20, "teleop_seconds": 140, "endgame_seconds": 30}
    spec["field_elements"] = [
        {"element_id": "canopy", "name": "CANOPY", "count": 2, "element_type": "goal", "manual_section": "5.2"},
        {"element_id": "nursery", "name": "NURSERY", "count": 2, "element_type": "placement", "manual_section": "5.3"},
        {"element_id": "trellis", "name": "TRELLIS", "count": 2, "element_type": "climb_structure", "manual_section": "5.4"}]
    spec["source"] = {"manual_title": GAME, "manual_version": "1", "entered_by": "admin", "llm_used": False,
                      "entry_started_at": now().isoformat(), "entry_completed_at": now().isoformat()}
    saved = admin.call("POST", f"/human-inputs/seasons/{SEASON}/specs",
                       json={"spec_json": spec, "created_by": "admin", "manual_id": manual["id"]})
    check = admin.call("POST", f"/human-inputs/specs/{saved['id']}/verification", json={"requested_by": "admin"})
    admin.call("POST", f"/human-inputs/specs/{saved['id']}/submit")
    approved = mentor.call("POST", f"/human-inputs/specs/{saved['id']}/review",
                           json={"reviewer": "mentor", "approve": True, "note": LABEL})
    record("game_spec", verification=str(check)[:900], status=approved and approved["status"])

    # The alliance-selection and playoff rules: last season's structure, each citation checked and replaced.
    sheet = admin.call("GET", f"/human-inputs/seasons/{SEASON}/ruleset-worksheet")
    ruleset = checked_rules(sheet["proposal"] if "proposal" in sheet else sheet["ruleset_json"])
    draft = admin.call("POST", "/human-inputs/rulesets", json={"ruleset_json": ruleset, "created_by": "admin"})
    admin.call("POST", f"/human-inputs/rulesets/{draft['id']}/submit")
    items = admin.call("GET", "/human-inputs/ruleset-review-checklist")["items"]
    done = mentor.call("POST", f"/human-inputs/rulesets/{draft['id']}/review", json={
        "reviewer": "mentor", "approve": True, "note": LABEL, "reviewer_qualification": f"{LABEL} reviewer",
        "checklist": {i["id"]: True for i in items}, "verified_sha256": draft["ruleset_sha256"]})
    record("ruleset", status=done and done["ruleset"]["status"])

    form = admin.call("GET", "/workspace/scouting/forms")["match"]
    admin.call("POST", "/workspace/scouting/forms", json={
        "kind": "match", "based_on": form["form_id"], "questions": [*form["questions"], *(
            {"label": label, "type": kind, "required": False, **({"options": list(TRELLIS)} if kind == "choice" else {})}
            for label, kind in (("Spores scored", "number"), ("Seeds scored", "number"), ("Trellis level", "choice"),
                                ("Broke down", "yes_no")))]})
    for person, allowed in (("newbie", False), ("scout1", False), ("coach", False), ("strategist", False)):
        answer = people[person].http.get("/workspace/settings")
        record("role_check", person=person, path="/workspace/settings", status=answer.status_code, allowed=allowed)


def checked_rules(ruleset: dict[str, Any]) -> dict[str, Any]:
    """The person's check: every carried-over citation replaced by the fake manual's own section."""
    def cite(value: Any, key: str = "") -> Any:
        if isinstance(value, dict):
            return {k: cite(v, k) for k, v in value.items()}
        if isinstance(value, list):
            return [cite(v, key) for v in value]
        if isinstance(value, str) and "UNVERIFIED" in value:
            return f"{LABEL} manual version 1, section " + ("10.6.4: more AUTO points wins" if key == "tie_rule" else "10.6")
        return value
    out = cite(ruleset)
    out["game_name"] = GAME
    out["manual"] = {"title": f"{LABEL} game manual", "version": "1"}
    return out


# --- the scouts ------------------------------------------------------------------------------------------------------------


def seen(robot: Robot, did: dict[str, Any], rng: random.Random, form: dict[str, str]) -> dict[str, Any]:
    """What a human scout writes down after watching one robot: roughly right, sometimes wrong, never the truth."""
    def rating(value: float, low: int = 0) -> int:
        return int(min(5, max(low, round(value + rng.gauss(0, 0.8)))))
    defended = did["job"] == "defend" and rng.random() < 0.93
    fed = did["job"] == "feed" and rng.random() < 0.9
    climb = did["climb"] if rng.random() < 0.95 else rng.choice(list(TRELLIS))
    report: dict[str, Any] = {
        "defense_rating": rating(0.5 + 4.5 * robot.defense, 1) if defended else rng.choice([0, 1, 2]) if rng.random() < 0.12 else None,
        "feeding_rating": rating(0.5 + 4.5 * robot.feeding, 1) if fed else rng.choice([0, 1, 2]) if rng.random() < 0.10 else None,
        "answers": {"auto_rating": rating(did["auto"] * 0.6), "endgame_rating": rating({"None": 0, "Root": 1, "Low": 2.5,
                                                                                        "Mid": 3.8, "High": 5}[climb]),
                    form["Spores scored"]: max(0, round(did["spores"] * rng.gauss(1, 0.15))),
                    form["Seeds scored"]: max(0, did["seeds"] + (rng.random() < 0.1)),
                    form["Trellis level"]: climb, form["Broke down"]: did["broke"]}}
    if rng.random() < 0.2:
        report["notes"] = rng.choice(["fast intake", "missed the vent twice", "driver looked nervous", "<b>good</b> & strong"])
    return report


def scout_match(people: dict[str, Person], season: Season, match: Match, form_id: int, form: dict[str, str]) -> int:
    rng = random.Random(f"{season.seed}:scout:{match.key}")
    robots = [(t, c) for c, teams in (("red", match.red), ("blue", match.blue)) for t in teams]
    if rng.random() < 0.06:  # two scouts mix up their robots
        robots[0], robots[1] = robots[1], robots[0]
    jobs = []
    for scout, (number, color), (watched, side) in zip(SCOUTS, robots, [(t, c) for c, ts in (("red", match.red), ("blue", match.blue)) for t in ts]):
        if rng.random() < 0.08:
            continue  # nobody watched this one
        body = {"match_key": match.key, "team_number": number, "form_id": form_id, "client_id": str(uuid.UUID(int=rng.getrandbits(128))),
                **seen(season.robots[watched], match.result[side]["robots"][watched], rng, form)}
        jobs.append((people[scout], body))
    with ThreadPoolExecutor(6) as pool:
        list(pool.map(lambda job: job[0].call("POST", "/workspace/scouting/reports", json=job[1]), jobs))
    if jobs:  # a phone that lost its connection sends the last report again: it must not count twice
        jobs[-1][0].call("POST", "/workspace/scouting/reports", json=jobs[-1][1])
    return len(jobs)


def scout_pits(people: dict[str, Person], season: Season, event: Event) -> None:
    pixel = photo()
    form = people["admin"].call("GET", "/workspace/scouting/forms")["pit"]
    rng = random.Random(f"{season.seed}:pits:{event.key}")
    strengths = {"scorer": "scoring spores fast", "defender": "defense", "feeder": "passing spores", "climber": "high climb",
                 "auto": "7 piece auto", "all_round": "a bit of everything", "basic": "still working on it"}
    for n, number in enumerate(event.teams):
        who, robot = people[SCOUTS[n % 6]], season.robots[number]
        who.call("POST", "/workspace/scouting/pits", json={"event_key": event.key, "team_number": number, "form_id": form["form_id"], "answers": {
            "drivetrain": rng.choice(["Swerve", "Swerve", "Swerve", "Tank"]), "weight": rng.randint(90, 115),
            "strength": strengths[robot.kind] if rng.random() < 0.8 else "everything!"}})  # teams oversell
        if n % 4 == 0:
            who.call("POST", "/workspace/scouting/photos", json={"event_key": event.key, "team_number": number, "image_base64": pixel})


def photo() -> str:
    import io

    from PIL import Image

    out = io.BytesIO()
    Image.new("RGB", (640, 480), (40, 120, 60)).save(out, "JPEG")
    return base64.b64encode(out.getvalue()).decode()


# --- one event -----------------------------------------------------------------------------------------------------------


def update(person: Person, event: Event, timeout: float = 90) -> None:
    """Open the event's page as people do, and wait until its own background updates have settled for a second."""
    first = last = person.call("GET", f"/events/{event.key}/data-status", expect=(200, 404))
    started = settled = time.monotonic()
    while time.monotonic() - started < timeout and not (last != first and time.monotonic() - settled > 1):
        time.sleep(0.2)
        seen = person.call("GET", f"/events/{event.key}/data-status", expect=(200, 404))
        if seen != last:
            last, settled = seen, time.monotonic()
    record("update", event=event.key, seconds=round(time.monotonic() - started, 1), changed=last != first)


def predict(people: dict[str, Person], matches: list[Match]) -> None:
    def one(match: Match) -> None:
        out = people["coach"].call("GET", f"/predictions/matches/{match.key}/win-probability", expect=(200, 422))
        value = out and (out.get("red_win_probability") if out.get("red_win_probability") is not None
                         else out.get("unvalidated_red_win_probability"))
        record("prediction", match=match.key, red=value, status=out and out.get("validation_status"),
               reason=out and (out.get("not_validated_reason") or out.get("error", {}).get("code")),
               model=out and out.get("model_type"))
    for match in matches:  # one at a time: libfaketime makes concurrent requests many times slower than they really are
        one(match)


def blocks(matches: list[Match], size: int) -> list[list[Match]]:
    return [matches[start:start + size] for start in range(0, len(matches), size)]


def look_around(people: dict[str, Person], event: Event, moment: str) -> None:
    """Open what each role opens, and check who may see what."""
    pages = {"analysis": f"/events/{event.key}/analysis", "forecast": f"/events/{event.key}/qualification-forecast",
             "skills": f"/workspace/skills?event_key={event.key}", "candidates": f"/events/{event.key}/alliance-selection/candidates",
             "metrics": f"/teams/{OUR_TEAM}/events/{event.key}/metrics", "strength": f"/teams/{OUR_TEAM}/events/{event.key}/strength",
             "summary": f"/workspace/scouting/summary?event_key={event.key}",
             "notebook": f"/workspace/scouting/teams?event_key={event.key}&team={event.teams[0]}",
             "types": f"/workspace/robot-types?event_key={event.key}"}
    for name, path in pages.items():
        started = time.monotonic()
        reply = people["strategist"].http.get(path)
        record("page", event=event.key, moment=moment, page=name, status=reply.status_code, seconds=round(time.monotonic() - started, 2),
               code=reply.json().get("error", {}).get("code") if reply.status_code != 200 else None,
               body=reply.json() if name in ("skills", "types", "forecast", "analysis") and reply.status_code == 200 else None)
        base = people["newbie"].http.get(path)
        record("role_check", person="newbie", path=path, status=base.status_code, allowed=name in ("analysis", "forecast"))


def play_event(people: dict[str, Person], season: Season, event: Event) -> None:
    from scripts.season_sim import team_eleven

    ours, viewer = event.key in WATCHED, people["strategist"]
    go_to(event.start - timedelta(hours=14))
    for person in people.values():
        person.enter()
    if ours:
        viewer.call("GET", "/events", params={"season": SEASON})
    if ours and event.key == WATCHED[0]:  # the administrator lists our events, so our pages open on the right one
        people["admin"].call("POST", "/workspace/settings", json={"team_event_keys": list(WATCHED), "pinned_event_key": None})
    update(viewer, event)
    go_to(event.start - timedelta(hours=1))
    update(viewer, event)
    form = people["admin"].call("GET", "/workspace/scouting/forms")["match"]
    ids = {q["label"]: q["id"] for q in form["questions"]}
    if ours:
        scout_pits(people, season, event)
    look_around(people, event, "before")
    for number, block in enumerate(blocks(event.quals, 6 if ours else 16)):
        go_to(block[0].time - timedelta(minutes=2))
        predict(people, block)
        if ours:
            team_eleven.prepare(people, event, [m for m in block if OUR_TEAM in m.red + m.blue])
        go_to(block[-1].done + timedelta(minutes=2))
        if ours:
            record("reports", event=event.key, sent=sum(scout_match(people, season, m, form["form_id"], ids) for m in block))
        outage = event.key == f"{SEASON}sim4" and number == 4  # the venue loses its connection to TBA for one block
        if outage:
            (STATE / "tba.down").touch()
        update(viewer, event, timeout=12 if outage else 90)
        if outage:
            record("outage", match_page=viewer.http.get(f"/events/{event.key}/matches").status_code)
            (STATE / "tba.down").unlink()
        if ours and number in (2, 6):
            look_around(people, event, f"after block {number + 1}")
    go_to(event.quals[-1].done + timedelta(minutes=8))
    update(viewer, event)
    look_around(people, event, "after quals")
    if ours:
        go_to(event.selection)
        team_eleven.draft(people, season, event)
    if ours:
        for match in event.playoffs:
            go_to(match.time - timedelta(minutes=3))
            update(viewer, event)
            predict(people, [match])
    go_to(event.playoffs[-1].done + timedelta(minutes=70))
    update(viewer, event)
    look_around(people, event, "after")


def main(argv: list[str]) -> None:
    season = load(STATE)
    if argv == ["kickoff"]:
        return kickoff()
    people = team()
    for key in [k for k in season.events] if argv == ["season"] else argv:
        started = time.monotonic()
        play_event(people, season, season.events[key])
        record("event_done", event=key, seconds=round(time.monotonic() - started))
    return None


if __name__ == "__main__":
    main(sys.argv[1:])
