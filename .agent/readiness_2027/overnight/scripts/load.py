"""Every official match with a score, 2019 and 2022-2026, as arrays. Usage: load.py TBA_DIR OUT_DIR"""
import glob, json, sys
from multiprocessing import Pool
import numpy as np
SRC, OUT = sys.argv[1], sys.argv[2]
SEASONS = (2019, 2022, 2023, 2024, 2025, 2026)
END = {2019: ("habClimbPoints",), 2022: ("endgamePoints",), 2023: ("endGameChargeStationPoints", "endGameParkPoints"),
       2024: ("endGameTotalStagePoints",), 2025: ("endGameBargePoints",), 2026: ("endGameTowerPoints",)}
ROBOT_END = {2019: ("endgameRobot", {"HabLevel1": 3, "HabLevel2": 6, "HabLevel3": 12}),
             2022: ("endgameRobot", {"Low": 4, "Mid": 6, "High": 10, "Traversal": 15}),
             2023: ("endGameChargeStationRobot", {"Park": 2, "Docked": 8}),
             2024: ("endGameRobot", {"Parked": 1, "StageLeft": 3, "StageRight": 3, "CenterStage": 3}),
             2025: ("endGameRobot", {"Parked": 2, "ShallowCage": 6, "DeepCage": 12}),
             2026: ("endGameTowerRobot", {"Level1": 10, "Level2": 20, "Level3": 30})}
def side(b, a, y):
    auto = b.get("autoPoints", b.get("totalAutoPoints", 0)) or 0
    end = sum(b.get(k) or 0 for k in END[y])
    name, points = ROBOT_END[y]
    robots = [points.get(b.get(f"{name}{i}"), 0) for i in (1, 2, 3)]
    return [a["score"], b.get("foulPoints") or 0, auto, end, b.get("rp") or 0, *robots]
def season(y):
    rows, teams, events = [], [], []
    for f in sorted(glob.glob(f"{SRC}/{y}*_matches.json")):
        for m in json.load(open(f)):
            r, b = m["alliances"]["red"], m["alliances"]["blue"]
            t = m.get("time") or m.get("actual_time")
            if not t or not m.get("score_breakdown") or min(r["score"] or -1, b["score"] or -1) < 0 and (r["score"], b["score"]) != (0, 0): continue
            ts = [[int("".join(c for c in k[3:] if c.isdigit())) for k in a["team_keys"]] for a in (r, b)]
            if any(len(x) < 3 or len(set(x)) < 3 for x in ts): continue
            dq = [sum(k in (a.get("dq_team_keys") or []) for k in a["team_keys"]) for a in (r, b)]
            rows.append([t, m["comp_level"] == "qm", m["match_number"], *dq, *side(m["score_breakdown"]["red"], r, y), *side(m["score_breakdown"]["blue"], b, y)])
            teams.append(ts[0][:3] + ts[1][:3]); events.append((m["event_key"], m["key"]))
    order = sorted(range(len(rows)), key=lambda i: (rows[i][0], events[i][1]))
    np.savez_compressed(f"{OUT}/{y}.npz", rows=np.array([rows[i] for i in order], float), teams=np.array([teams[i] for i in order]),
                        event=np.array([events[i][0] for i in order]), key=np.array([events[i][1] for i in order]))
    a = np.array(rows); return f"{y}: {len(rows)} matches, {int(a[:,1].sum())} quals, mean score {a[:,5].mean():.0f}, auto {a[:,7].mean():.0f}, end {a[:,8].mean():.1f}, robots end {a[:,10:13].sum(1).mean():.1f}"
if __name__ == "__main__":
    with Pool(3) as p: print("\n".join(p.map(season, SEASONS)))
