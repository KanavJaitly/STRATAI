"""Mark the app's answers in a finished simulation against what the fake season really was.

    SIM_STATE=... python -m scripts.season_sim.score

It prints: every problem and slow answer, who could open what, predictions against results, the guessed robot types
against the secret ones, the skills graph against the robots' real abilities, and the draft advice.
None of it says how accurate StratAI is on the real 2027 game: the robots follow rules written by the same hand.
"""

from __future__ import annotations

import json
import math
import statistics
from collections import Counter, defaultdict
from typing import Any

from scripts.season_sim.game import Season
from scripts.season_sim.run import STATE, WATCHED
from scripts.season_sim.servers import load

SECRET = {"basic": "developing"}  # the same type under the app's name; every other name is shared


def predictions(season: Season, rows: list[dict[str, Any]]) -> None:
    matches = {m.key: m for e in season.events.values() for m in [*e.quals, *e.playoffs]}
    groups: dict[str, list[tuple[float, int, bool]]] = defaultdict(list)
    for row in {r["match"]: r for r in rows}.values():
        match = matches[row["match"]]
        winner = match.result["winner"]
        if row["red"] is None or not winner:
            groups[f"no number or a tie ({row['reason']})"].append((0.5, 0, False))
            continue
        red, blue = (sum(season.robots[t].value() for t in side) for side in (match.red, match.blue))
        for group in ("all", match.event, "playoffs" if match.level != "qm" else "qualification"):
            groups[group].append((row["red"], int(winner == "red"), (red > blue) == (winner == "red")))
    print(f"{'':34}{'n':>5}{'right':>8}{'Brier':>8}   the truly stronger side won")
    for name, rows_ in groups.items():
        sure = [(p, y) for p, y, _ in rows_ if p != 0.5]
        right = sum((p > 0.5) == bool(y) for p, y in sure) / max(1, len(sure))
        print(f"{name[:33]:34}{len(rows_):5}{right:8.0%}{statistics.mean((p - y) ** 2 for p, y, _ in rows_):8.3f}"
              f"   {statistics.mean(t for *_, t in rows_):.0%}")
    print("Said for one side / how often it won:")
    bins: dict[int, list[int]] = defaultdict(list)
    for p, y, _ in groups["all"]:
        favourite, won = (p, y) if p >= 0.5 else (1 - p, 1 - y)
        bins[min(9, int(favourite * 10 + 1e-9))].append(won)
    for low, won in sorted(bins.items()):
        print(f"  {low * 10}-{low * 10 + 10}%: {statistics.mean(won):.0%} of {len(won)}")


def types(season: Season, rows: list[dict[str, Any]]) -> None:
    for row in rows:
        table: Counter[tuple[str, str]] = Counter()
        sure: Counter[bool] = Counter()
        for team in row["body"]["teams"]:
            kind = season.robots[team["team_number"]].kind
            kind = SECRET.get(kind, kind)
            table[kind, team["type"] or "unknown"] += 1
            if team["type"] and team["sure"]:
                sure[team["type"] == kind] += 1
        right, total = sum(n for (a, b), n in table.items() if a == b), sum(table.values())
        known = total - sum(n for (_, b), n in table.items() if b == "unknown")
        print(f"{row['event']} {row['moment']:15} {right} right of {known} named ({total} robots); when it was sure: "
              f"{sure[True]} of {sum(sure.values())}")
        if row["moment"] == "after":
            wrong = Counter({f"{a} called {b}": n for (a, b), n in table.items() if a != b and b != "unknown"})
            print("   mistakes:", ", ".join(f"{n} {what}" for what, n in wrong.most_common()) or "none")
            real = defaultdict(list)
            for team, robot in season.robots.items():
                if team in season.events[row["event"]].teams:
                    real[SECRET.get(robot.kind, robot.kind)].append(robot.value())
            for t in row["body"]["types"]:
                if t["teams"]:
                    print(f"   {t['type']:11} {t['teams']:3} teams, won {t['matches_won'] / max(1, t['matches_played']):.0%}; "
                          f"truly worth {statistics.mean(real[t['type']]) if real[t['type']] else math.nan:.0f} points a match")


def rank_agreement(a: list[float], b: list[float]) -> float:
    def ranks(values: list[float]) -> list[float]:
        return [sum(v < x for v in values) + (sum(v == x for v in values) - 1) / 2 for x in values]
    return statistics.correlation(ranks(a), ranks(b)) if len(a) > 2 and len(set(a)) > 1 else math.nan


def skills(season: Season, rows: list[dict[str, Any]]) -> None:
    truth = {"scoring": lambda r: r.value(), "auto": lambda r: r.auto, "defense": lambda r: r.defense, "feeding": lambda r: r.feeding,
             "endgame": lambda r: {"None": 0, "Root": 3, "Low": 6, "Mid": 10, "High": 15}[r.climb] * r.climb_rate}
    for row in rows:
        if row["moment"] != "after":
            continue
        sources = {s["skill"]: s["source"] for s in row["body"]["skills"]}
        parts = []
        for skill, real in truth.items():
            known = [(t["skills"][skill]["standing"], real(season.robots[t["team_number"]])) for t in row["body"]["teams"]
                     if t["skills"][skill]["standing"] is not None]
            parts.append(f"{skill} {rank_agreement([a for a, _ in known], [b for _, b in known]):.2f} ({len(known)} teams, {sources[skill]})")
        print(f"{row['event']}: " + ", ".join(parts))


def main() -> None:
    season = load(STATE)
    rows = [json.loads(line) for line in (STATE / "results.jsonl").read_text().splitlines()]
    by: dict[str, list[dict[str, Any]]] = defaultdict(list)
    for row in rows:
        by[row["kind"]].append(row)
    print("What was recorded:", dict(Counter(r["kind"] for r in rows)))
    print("\nPROBLEMS")
    for (what, example), n in Counter((f"{p['method']} {p['path'].split('?')[0]} {p['status']}", p["body"][:200]) for p in by["problem"]).most_common(20):
        print(f"  {n}x {what}: {example}")
    print("  slow answers:", [(s["path"][:60], s["seconds"]) for s in by["slow"]][:10] or "none")
    print("  updates that brought nothing new:", [(u["event"], u["at"]) for u in by["update"] if not u["changed"]] or "none")
    checks = by["role_check"]
    print("  opened by someone who may not:", [c for c in checks if (c["status"] == 200) and not c["allowed"]] or f"none of {len(checks)} tries")
    print("  refused although allowed:", Counter(c["path"].split("?")[0] for c in checks if c["status"] == 403 and c["allowed"]) or "none")
    print("  pages not answered 200:", Counter((p["page"], p["moment"], p["status"], p["code"]) for p in by["page"] if p["status"] != 200) or "none")
    print("\nPREDICTIONS")
    predictions(season, by["prediction"])
    pages = {name: [p for p in by["page"] if p["page"] == name and p["status"] == 200 and p["event"] in WATCHED] for name in ("types", "skills")}
    print("\nROBOT TYPES")
    types(season, pages["types"])
    print("\nSKILLS GRAPH (1 = the same order as the robots' real ability)")
    skills(season, pages["skills"])
    print("\nTEAM 11'S MATCHES")
    print("  strategy answers:", Counter((m["match"][4:].split("_")[0], "plan" if m["planned"] else "no plan: " + ", ".join(m["reasons"])) for m in by["our_match"]))
    print("  briefings:", Counter(m["briefing"] for m in by["our_match"]))
    print("\nDRAFTS")
    for advice in by["advice"]:
        given = advice["advice"] or {}
        first = (given.get("primary") or {}).get("team_number")
        event = season.events[advice["event"]]
        free = sorted((t for t in event.teams if t not in advice["taken"]), key=lambda t: -season.robots[t].value())
        place = free.index(first) + 1 if first in free else None
        print(f"  {advice['event']} turn {advice['turn']} seed {advice['seed']}: {given.get('status')} from {given.get('source')}; first choice "
              f"{first} is really number {place} of {len(free)} left; {given.get('withheld')}")
    for row in by["draft"] + by["draft_refused"]:
        if "error" in row:
            print("  ", row["kind"], row["event"], row["error"])


if __name__ == "__main__":
    main()
