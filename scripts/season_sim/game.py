"""The FAKE game, its robots, and a pretend Blue Alliance and Statbotics that reveal the season as the clock moves.

Everything here is invented. The game only borrows the theme of the name BIOCORE; it is not a prediction of the real
2027 rules. Team numbers of the Mid-Atlantic district are reused so last season's ratings carry over, but every robot's
ability and type is drawn at random and says nothing about the real team.

Each robot has a secret type (`Robot.kind`) that the app never sees. What the app gets is what it would get in a real
season: match results in TBA's format, Statbotics once it "comes back", and noisy scouting reports.
"""

from __future__ import annotations

import json
import math
import random
from dataclasses import dataclass, field
from datetime import datetime, timedelta
from typing import Any
from zoneinfo import ZoneInfo

LABEL = "FAKE (simulation)"
SEASON = 2027
GAME = "BIOCORE (FAKE SIMULATION)"
OUR_TEAM = 11
ROOKIES = [99701, 99702, 99703, 99704, 99705, 99706]
EASTERN = ZoneInfo("America/New_York")
RESULT_DELAY = timedelta(minutes=4)

POINTS = {"spore_auto": 3, "spore": 2, "seed_auto": 6, "seed": 4, "leave": 3, "foul": 5}
TRELLIS = {"None": 0, "Root": 3, "Low": 6, "Mid": 10, "High": 15}
BLOOM_SPORES, NURSERY_SEEDS, TRELLIS_POINTS = 40, 7, 21  # the three bonus ranking points

# How many robots of each type; how much each does in a match when nothing interferes.
KINDS = {"scorer": 13, "defender": 9, "feeder": 8, "climber": 8, "auto": 7, "all_round": 8, "basic": 7}
CYCLES = {"scorer": 19.0, "defender": 7.0, "feeder": 8.0, "climber": 9.0, "auto": 11.0, "all_round": 14.0, "basic": 5.0}
AUTO = {"scorer": 3.0, "defender": 1.5, "feeder": 1.5, "climber": 1.5, "auto": 7.0, "all_round": 4.5, "basic": 0.7}
CLIMB = {"scorer": ("Mid", 0.6), "defender": ("Low", 0.6), "feeder": ("Low", 0.6), "climber": ("High", 0.9),
         "auto": ("Low", 0.65), "all_round": ("Mid", 0.8), "basic": ("Root", 0.5)}


@dataclass
class Robot:
    team: int
    kind: str
    cycles: float
    auto: float
    climb: str
    climb_rate: float
    defense: float  # 0 to 1
    feeding: float  # 0 to 1
    breaks: float  # chance of a breakdown in a match

    def value(self) -> float:
        """What this robot is worth to an alliance in points a match, by the simulation's own rules (never shown to
        the app): its scoring, what its defense takes from the opponents' best scorer, what its feeding adds."""
        defends, feeds = habits(self)
        own = self.auto * POINTS["spore_auto"] + self.cycles * 2.3 * (1 - 0.65 * defends) * (1 - 0.5 * feeds)
        climb = TRELLIS[self.climb] * self.climb_rate
        return (own + climb + 38 * 0.55 * self.defense * defends + 55 * 0.4 * self.feeding * feeds) * (1 - 0.6 * self.breaks)


def habits(robot: Robot) -> tuple[float, float]:
    """How often it spends the match defending, and feeding."""
    return ({"defender": 0.8, "basic": 0.25}.get(robot.kind, 0.07), {"feeder": 0.85}.get(robot.kind, 0.06))


@dataclass
class Match:
    key: str
    event: str
    level: str
    set_number: int
    number: int
    time: datetime
    red: list[int]
    blue: list[int]
    result: dict[str, Any] = field(default_factory=dict)  # by colour: score, breakdown, and what each robot really did

    @property
    def done(self) -> datetime:
        return self.time + RESULT_DELAY


@dataclass
class Event:
    key: str
    name: str
    week: int
    start: datetime  # 9:00 on the first day
    teams: list[int]
    district_championship: bool = False
    quals: list[Match] = field(default_factory=list)
    playoffs: list[Match] = field(default_factory=list)
    ranks: dict[int, int] = field(default_factory=dict)
    alliances: list[list[int]] = field(default_factory=list)
    picks: list[tuple[int, int, str]] = field(default_factory=list)  # (seed, team, "captain" | "pick" | "decline")
    selection: datetime | None = None
    champion: int | None = None

    @property
    def end(self) -> datetime:
        return self.start + timedelta(days=1)


class Season:
    """The whole season, worked out in advance from one seed and shown only up to the clock's time."""

    def __init__(self, veterans: dict[int, float], seed: int) -> None:
        """`veterans`: each returning team's standing last season, as a z-score."""
        self.rng = random.Random(seed)
        self.seed = seed
        self.robots = self._robots(veterans)
        self.events: dict[str, Event] = {}
        self._play()

    # --- the robots ---

    def _robots(self, veterans: dict[int, float]) -> dict[int, Robot]:
        teams = sorted(veterans) + ROOKIES
        kinds = [k for k, n in KINDS.items() for _ in range(n)]
        self.rng.shuffle(kinds)
        out = {}
        for team, kind in zip(teams, kinds):
            ability = 0.6 * veterans.get(team, -0.5) + 0.8 * self.rng.gauss(0, 1)
            up = math.exp(0.16 * ability)
            level, rate = CLIMB[kind]
            out[team] = Robot(
                team, kind, CYCLES[kind] * up, AUTO[kind] * up, level, min(0.97, max(0.1, rate + 0.06 * ability)),
                defense=min(1, max(0.02, (0.8 if kind == "defender" else 0.3 if kind in ("all_round", "basic") else 0.2)
                                   + self.rng.gauss(0, 0.09))),
                feeding=min(1, max(0.02, (0.8 if kind == "feeder" else 0.3 if kind == "all_round" else 0.15)
                                   + self.rng.gauss(0, 0.09))),
                breaks=min(0.3, max(0.01, 0.08 - 0.03 * ability + self.rng.gauss(0, 0.03))))
        return out

    # --- one match ---

    def _alliance(self, teams: list[int], week: int, playoffs: bool) -> dict[int, dict[str, Any]]:
        did = {}
        for team in teams:
            robot = self.robots[team]
            broke = self.rng.random() < robot.breaks
            defends, feeds = habits(robot)
            job = "defend" if self.rng.random() < defends else "feed" if self.rng.random() < feeds else "score"
            pace = robot.cycles * 1.04 ** week * (0.65 if broke else 1) * (1.05 if playoffs else 1)
            pace *= {"defend": 0.35, "feed": 0.5, "score": 1.0}[job]
            did[team] = {"job": job, "broke": broke, "pace": pace, "auto": max(0, round(self.rng.gauss(robot.auto, 1.0))),
                         "leave": not broke or self.rng.random() < 0.5,
                         "climb": robot.climb if not broke and self.rng.random() < robot.climb_rate
                         else "Root" if self.rng.random() < 0.5 else "None"}
        return did

    def _match(self, match: Match, week: int) -> None:
        sides = {c: self._alliance(t, week, match.level != "qm") for c, t in (("red", match.red), ("blue", match.blue))}
        for color, other in (("red", "blue"), ("blue", "red")):
            mine, theirs = sides[color], sides[other]
            for team, did in mine.items():  # a feeder speeds up its partners; a defender slows the best opponent
                if did["job"] == "feed" and not did["broke"]:
                    for partner in mine:
                        if partner != team:
                            mine[partner]["pace"] *= 1 + 0.4 * self.robots[team].feeding
                if did["job"] == "defend" and not did["broke"]:
                    target = max(theirs, key=lambda t: self.robots[t].cycles)
                    theirs[target]["pace"] *= 1 - 0.55 * self.robots[team].defense
        fouls = {}
        for color, mine in sides.items():
            fouls[color] = sum(self.rng.random() < (0.35 if d["job"] == "defend" else 0.12) for d in mine.values())
            for did in mine.values():
                pieces = max(0, round(self.rng.gauss(did["pace"], 1.2 + 0.12 * did["pace"])))
                did["seeds"] = sum(self.rng.random() < 0.15 for _ in range(pieces))
                did["spores"] = pieces - did["seeds"]
        for color, other in (("red", "blue"), ("blue", "red")):
            match.result[color] = self._score(sides[color], fouls[other])
        self._decide(match)

    def _score(self, side: dict[int, dict[str, Any]], opponent_fouls: int) -> dict[str, Any]:
        did = list(side.values())
        auto_spores, spores, seeds = (sum(d[k] for d in did) for k in ("auto", "spores", "seeds"))
        auto = auto_spores * POINTS["spore_auto"] + sum(d["leave"] for d in did) * POINTS["leave"]
        trellis = sum(TRELLIS[d["climb"]] for d in did)
        teleop = spores * POINTS["spore"] + seeds * POINTS["seed"] + trellis
        fouls = opponent_fouls * POINTS["foul"]
        body = {"autoGrowthPoints": auto, "driverGrowthPoints": teleop, "contaminationPoints": fouls, "adjustPoints": 0,
                "canopy": {"trellisPoints": trellis, "sporeCount": spores, "autoSporeCount": auto_spores},
                "nursery": {"seedCount": seeds, "rows": [{"row": 1, "seeds": min(seeds, 4)}, {"row": 2, "seeds": max(0, seeds - 4)}]},
                "colonyPoints": auto + teleop + fouls, "bloomBonusAchieved": spores + auto_spores >= BLOOM_SPORES,
                "nurseryBonusAchieved": seeds >= NURSERY_SEEDS, "trellisBonusAchieved": trellis >= TRELLIS_POINTS}
        for n, d in enumerate(did, start=1):
            body |= {f"autoLeaveRobot{n}": "Yes" if d["leave"] else "No", f"trellisRobot{n}": d["climb"]}
        body["rp"] = body["bloomBonusAchieved"] + body["nurseryBonusAchieved"] + body["trellisBonusAchieved"]
        return {"score": auto + teleop + fouls, "body": body, "robots": side}

    def _decide(self, match: Match) -> None:
        red, blue = match.result["red"], match.result["blue"]
        if match.level != "qm" and red["score"] == blue["score"]:  # the fake manual's playoff tiebreaker: more auto points
            winner = "red" if red["body"]["autoGrowthPoints"] >= blue["body"]["autoGrowthPoints"] else "blue"
        else:
            winner = "red" if red["score"] > blue["score"] else "blue" if blue["score"] > red["score"] else ""
        match.result["winner"] = winner
        if match.level == "qm":
            red["body"]["rp"] += 3 if winner == "red" else 1 if not winner else 0
            blue["body"]["rp"] += 3 if winner == "blue" else 1 if not winner else 0

    # --- the season ---

    def _play(self) -> None:
        others = [t for t in self.robots if t != OUR_TEAM]
        self.rng.shuffle(others)
        # Everyone plays two of the five events and forty play a third: 32 teams at each. Team 11 is at weeks 2 and 4.
        slots: list[set[int]] = [set() for _ in range(5)]
        slots[1].add(OUR_TEAM)
        slots[3].add(OUR_TEAM)
        for _round in range(3):
            for team in others:
                free = [s for s in sorted(range(5), key=lambda i: (len(slots[i]), self.rng.random()))
                        if len(slots[s]) < 32 and team not in slots[s]]
                if free:
                    slots[free[0]].add(team)
        points = dict.fromkeys(self.robots, 0)
        for week, teams in enumerate(slots):
            start = datetime(SEASON, 3, 6, 9, tzinfo=EASTERN) + timedelta(days=7 * week)
            event = Event(f"{SEASON}sim{week + 1}", f"{LABEL} District Event {week + 1}", week, start, sorted(teams))
            self._run(event, points)
        ranked = sorted((t for t in points if t != OUR_TEAM), key=lambda t: -points[t])[:39]  # Team 11 hosts
        self._run(Event(f"{SEASON}simcmp", f"{LABEL} District Championship", 5, datetime(SEASON, 4, 10, 9, tzinfo=EASTERN),
                        sorted([*ranked, OUR_TEAM]), True), points)

    def _run(self, event: Event, points: dict[int, int]) -> None:
        self.events[event.key] = event
        self._schedule(event)
        for match in event.quals:
            self._match(match, event.week)
        event.ranks = self.ranking(event, event.quals)
        self._select(event)
        self._bracket(event)
        for team, rank in event.ranks.items():
            points[team] += max(0, 24 - rank // 2)
        for seed, alliance in enumerate(event.alliances, start=1):
            for team in alliance:
                points[team] += 17 - seed + (20 if seed == event.champion else 0)

    def _schedule(self, event: Event) -> None:
        order: list[int] = []
        for _ in range(12):  # twelve matches each
            round_ = event.teams[:]
            while True:
                self.rng.shuffle(round_)
                joined = order[-(len(order) % 6):] if len(order) % 6 else []
                if not set(joined) & set(round_[:6 - len(joined)] if joined else []):
                    break
            order += round_
        when = event.start
        for n in range(len(order) // 6):
            six = order[6 * n:6 * n + 6]
            event.quals.append(Match(f"{event.key}_qm{n + 1}", event.key, "qm", 1, n + 1, when, six[:3], six[3:]))
            when += timedelta(minutes=8)
            if when.hour == 12:
                when += timedelta(hours=1)
            if when.hour >= 18:
                when = event.start + timedelta(days=1)

    def ranking(self, event: Event, played: list[Match]) -> dict[int, int]:
        rp, score, count = ({t: 0.0 for t in event.teams} for _ in range(3))
        for match in played:
            for color, teams in (("red", match.red), ("blue", match.blue)):
                for team in teams:
                    rp[team] += match.result[color]["body"]["rp"]
                    score[team] += match.result[color]["score"]
                    count[team] += 1
        order = sorted(event.teams, key=lambda t: (-rp[t] / max(1, count[t]), -score[t], t))
        return {t: i for i, t in enumerate(order, start=1)}

    def _select(self, event: Event) -> None:
        """Alliance selection by the fake manual: eight alliances, two serpentine rounds. Captains know robots roughly."""
        event.selection = event.quals[-1].done + timedelta(minutes=30)
        by_rank = sorted(event.ranks, key=event.ranks.__getitem__)
        taken: set[int] = set()
        declined: set[int] = set()

        def best(seed: int) -> int:
            free = [t for t in by_rank if t not in taken and t not in declined]
            return max(free, key=lambda t: self.robots[t].value() + self.rng.gauss(0, 7))
        for seed in range(1, 9):
            captain = next(t for t in by_rank if t not in taken)
            taken.add(captain)
            event.picks.append((seed, captain, "captain"))
            pick = best(seed)
            if pick in by_rank[:8] and self.rng.random() < 0.15:  # a top team would rather be a captain
                declined.add(pick)
                event.picks.append((seed, pick, "decline"))
                pick = best(seed)
            taken.add(pick)
            event.picks.append((seed, pick, "pick"))
            event.alliances.append([captain, pick])
        for seed in range(8, 0, -1):
            pick = best(seed)
            taken.add(pick)
            event.picks.append((seed, pick, "pick"))
            event.alliances[seed - 1].append(pick)

    def _bracket(self, event: Event) -> None:
        when = event.selection + timedelta(minutes=45)

        def play(level: str, set_number: int, number: int, red: int, blue: int) -> tuple[int, int]:
            nonlocal when
            key = f"{event.key}_{'f1m' + str(number) if level == 'f' else f'sf{set_number}m1'}"
            match = Match(key, event.key, level, set_number, number, when, event.alliances[red - 1], event.alliances[blue - 1])
            self._match(match, event.week)
            event.playoffs.append(match)
            when += timedelta(minutes=9)
            return (red, blue) if match.result["winner"] == "red" else (blue, red)
        w, l = {}, {}
        first = {1: (1, 8), 2: (4, 5), 3: (2, 7), 4: (3, 6)}
        later = {5: (("l", 1), ("l", 2)), 6: (("l", 3), ("l", 4)), 7: (("w", 1), ("w", 2)), 8: (("w", 3), ("w", 4)),
                 9: (("l", 7), ("w", 6)), 10: (("l", 8), ("w", 5)), 11: (("w", 7), ("w", 8)), 12: (("w", 10), ("w", 9)),
                 13: (("l", 11), ("w", 12))}
        for n in range(1, 14):
            pair = first.get(n) or tuple({"w": w, "l": l}[side][m] for side, m in later[n])
            w[n], l[n] = play("sf", n, 1, min(pair), max(pair))
        wins, number = {w[11]: 0, w[13]: 0}, 0
        while max(wins.values()) < 2:
            number += 1
            wins[play("f", 1, number, min(wins), max(wins))[0]] += 1
        event.champion = max(wins, key=wins.__getitem__)


# --- the pretend sources -------------------------------------------------------------------------------------------------


def _public(match: Match, now: datetime, corrected: set[str]) -> dict[str, Any]:
    """The match as TBA shows it at `now`."""
    at = int(match.time.timestamp())
    done = match.done <= now
    alliances, breakdown = {}, {}
    for color, teams in (("red", match.red), ("blue", match.blue)):
        side = match.result[color]
        alliances[color] = {"team_keys": [f"frc{t}" for t in teams], "score": side["score"] if done else -1,
                            "surrogate_team_keys": [], "dq_team_keys": []}
        breakdown[color] = side["body"]
    out = {"key": match.key, "event_key": match.event, "comp_level": match.level, "set_number": match.set_number,
           "match_number": match.number, "time": at, "predicted_time": at + 60, "actual_time": at + 30 if done else None,
           "post_result_time": int(match.done.timestamp()) if done else None, "videos": [{"type": "youtube", "key": "fake"}] if now > match.done + timedelta(minutes=40) else [],
           "winning_alliance": match.result["winner"] if done else "", "score_breakdown": breakdown if done else None,
           "alliances": alliances}
    out = json.loads(json.dumps(out))
    if done and match.key in corrected and now < match.done + timedelta(hours=1):  # first posted 20 points too high
        out["alliances"]["red"]["score"] += 20
        out["score_breakdown"]["red"]["colonyPoints"] += 20
        out["score_breakdown"]["red"]["driverGrowthPoints"] += 20
        red, blue = (out["alliances"][c]["score"] for c in ("red", "blue"))
        out["winning_alliance"] = "red" if red > blue else "blue" if blue > red else ""
    return out


class Down(RuntimeError):
    """The pretend source does not answer."""


class FakeTBA:
    """The Blue Alliance's answers, showing only what is public at the clock's time."""

    def __init__(self, season: Season) -> None:
        self.season = season
        self.corrected = {f"{SEASON}sim2_qm9", f"{SEASON}sim4_qm30"}

    def answer(self, path: str, now: datetime) -> Any:
        """The body of GET `path`; KeyError for a page TBA does not have."""
        kind, name, *rest = path.strip("/").split("/")
        if kind == "events":
            return [self._event(e) for e in self.season.events.values()] if name == str(SEASON) else []
        if kind == "team":
            return self._team(int(name.removeprefix("frc")))
        event = self.season.events[name]
        return {"": self._event, "teams": lambda e: [self._team(t) for t in e.teams],
                "matches": lambda e: self._matches(e, now), "rankings": lambda e: self._rankings(e, now),
                "alliances": lambda e: self._alliances(e, now)}[rest[0] if rest else ""](event)

    @staticmethod
    def _event(event: Event) -> dict[str, Any]:
        return {"key": event.key, "name": event.name, "short_name": event.name, "event_code": event.key[4:],
                "week": event.week, "event_type": 2 if event.district_championship else 1, "year": SEASON,
                "start_date": str(event.start.date()), "end_date": str(event.end.date()), "city": "Fakeville",
                "state_prov": "NJ", "country": "USA", "timezone": "America/New_York", "playoff_type": 10,
                "district": {"key": "2027fma", "year": SEASON, "abbreviation": "fma", "display_name": "FIRST Mid-Atlantic"}}

    @staticmethod
    def _team(team: int) -> dict[str, Any]:
        return {"key": f"frc{team}", "team_number": team, "name": f"{LABEL} {team}", "nickname": f"Team {team}",
                "city": "Fakeville", "state_prov": "NJ", "country": "USA", "rookie_year": SEASON if team in ROOKIES else 2010}

    def _matches(self, event: Event, now: datetime) -> list[dict[str, Any]]:
        shown = event.quals if now >= event.start - timedelta(hours=2) else []
        return [_public(m, now, self.corrected)
                for m in [*shown, *(m for m in event.playoffs if m.done <= now or self._known(event, m, now))]]

    @staticmethod
    def _known(event: Event, match: Match, now: datetime) -> bool:
        """A playoff match is listed once its alliances are known: here, once every earlier playoff match is over."""
        if now < event.selection + timedelta(minutes=20):
            return False
        return all(m.done <= now for m in event.playoffs[:event.playoffs.index(match)])

    def _rankings(self, event: Event, now: datetime) -> dict[str, Any] | None:
        played = [m for m in event.quals if m.done <= now]
        if not played:
            return None
        counts = {t: sum(t in m.red or t in m.blue for m in played) for t in event.teams}
        return {"rankings": [
            {"rank": r, "team_key": f"frc{t}", "matches_played": counts[t], "dq": 0, "qual_average": None,
             "record": {"wins": 0, "losses": 0, "ties": 0}, "sort_orders": [], "extra_stats": []}
            for t, r in self.season.ranking(event, played).items()], "sort_order_info": [], "extra_stats_info": []}

    @staticmethod
    def _alliances(event: Event, now: datetime) -> list[dict[str, Any]] | None:
        if now < event.selection + timedelta(minutes=20):
            return None
        return [{"name": f"Alliance {n}", "picks": [f"frc{t}" for t in teams], "declines": [], "backup": None}
                for n, teams in enumerate(event.alliances, start=1)]


class FakeStatbotics:
    """Down until week 4, then answers with its own noisy idea of each robot's points."""

    def __init__(self, season: Season) -> None:
        self.season = season
        self.back = datetime(SEASON, 3, 26, tzinfo=EASTERN)

    def answer(self, path: str, now: datetime) -> dict[str, Any]:
        _, number, event_key = path.strip("/").split("/")
        team, event = int(number), self.season.events[event_key]
        if now < self.back:
            raise Down("Statbotics is down")
        robot = self.season.robots[team]
        rng = random.Random(f"{self.season.seed}:{team}:{event_key}")
        played = [m for m in [*event.quals, *event.playoffs] if m.done <= now and team in [*m.red, *m.blue]]
        sides = [("red" if team in m.red else "blue", m.result["winner"]) for m in played]
        wins, losses = sum(side == won for side, won in sides), sum(bool(won) and side != won for side, won in sides)
        auto = robot.auto * POINTS["spore_auto"] + 2 + rng.gauss(0, 1.5)
        climb = TRELLIS[robot.climb] * robot.climb_rate + rng.gauss(0, 1.2)
        defends, feeds = habits(robot)
        teleop = robot.cycles * 1.04 ** event.week * 2.3 * (1 - 0.65 * defends) * (1 - 0.5 * feeds) + climb + rng.gauss(0, 4)
        return {"team": team, "event": event_key, "year": SEASON,
                "epa": {"total_points": round(auto + teleop, 2),
                        "breakdown": {"auto_points": round(auto, 2), "teleop_points": round(teleop, 2),
                                      "endgame_points": round(climb, 2)}},
                "record": {"total": {"wins": wins, "losses": losses, "ties": len(played) - wins - losses, "count": len(played)}}}
