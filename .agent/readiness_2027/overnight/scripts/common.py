"""Shared: the season arrays, today's rating replayed over them, and the scores used to judge a prediction."""
import json, math, os, sys
from pathlib import Path
import numpy as np
ROOT = Path(__file__).resolve().parents[4]; sys.path.insert(0, str(ROOT))
from ml.ratings.team_strength import SeasonStrengths, StrengthMatch, StrengthSettings, next_season  # noqa: E402
DATA = Path(os.environ["OVERNIGHT_DATA"]); SEASONS = (2019, 2022, 2023, 2024, 2025, 2026)
MODEL = json.loads((ROOT / "deploy/ml_registry/score_rating/v2/model.json").read_text())
C = dict(time=0, qual=1, num=2, dqr=3, dqb=4); PART = dict(score=0, foul=1, auto=2, end=3, rp=4, r1=5, r2=6, r3=7)
def load(y):
    d = np.load(DATA / f"{y}.npz"); return {k: d[k] for k in d.files}
def red(d, part): return d["rows"][:, 5 + PART[part]]
def blue(d, part): return d["rows"][:, 13 + PART[part]]
def settings():
    s = MODEL.get("settings") or MODEL["parameters"]
    return StrengthSettings(**{k: s[k] for k in StrengthSettings.__dataclass_fields__})
def outcome(d):
    diff = red(d, "score") - blue(d, "score"); return np.sign(diff)
def judge(p, w):
    """Ties are left out. Exactly 50% counts half."""
    k = w != 0; p, y = np.clip(p[k], 1e-6, 1 - 1e-6), (w[k] > 0).astype(float)
    acc = np.where(np.abs(p - .5) < 1e-12, .5, (p > .5) == (y > 0)).mean()
    return dict(n=int(k.sum()), acc=round(100 * acc, 2), brier=round(float(((p - y) ** 2).mean()), 4),
                logloss=round(float(-(y * np.log(p) + (1 - y) * np.log(1 - p)).mean()), 4))
def chain(target, s=None, seasons=SEASONS, tag=None):
    """Replay the rating on any alliance number. target(d, y) -> (red, blue) arrays. Per season: value and variance of each
    robot just before each match, its matches played, and the strengths the season started from."""
    s = s or settings(); start, out, last = {}, {}, None
    for y in seasons:
        d = load(y); r, b = target(d, y); t = d["rows"][:, 0]
        for _ in range(0 if last is None else y - last): start = next_season(s, start)
        ms = [StrengthMatch(float(t[i]), str(d["key"][i]), str(d["event"][i]), tuple(map(int, d["teams"][i][:3])), tuple(map(int, d["teams"][i][3:])),
                            float(r[i]), float(b[i]), 0, 0, bool(d["rows"][i, 1])) for i in range(len(t))]
        run = SeasonStrengths(s, ms, start); n = len(ms); val, var, played, moved = np.zeros((n, 6)), np.zeros((n, 6)), np.zeros((n, 6), int), np.zeros((n, 6), bool)
        for i, m in enumerate(ms):
            for j, team in enumerate((*m.red, *m.blue)):
                f = run.before(team, m.time)
                if f is None: val[i, j], var[i, j] = start.get(team, (s.new_team_value, s.new_team_variance))
                else: val[i, j], var[i, j], played[i, j], moved[i, j] = f.value, f.variance, f.season_matches, f.event != m.event
        out[y] = dict(val=val, var=var, played=played, moved=moved); start, last = run.final(), y
    return out
def prob(c, d, s=None, sharp=None):
    s = s or settings(); v = c["var"].sum(1) + c["moved"].sum(1) * s.event_drift + 2 * s.noise * (1 - s.alliance_correlation)
    edge = c["val"][:, :3].sum(1) - c["val"][:, 3:].sum(1); k = np.where(d["rows"][:, 1] > 0, s.sharpness, s.playoff_sharpness) if sharp is None else sharp
    z = k * edge / np.sqrt(v); return np.array([0.5 * math.erfc(-x / math.sqrt(2)) for x in z]), z
