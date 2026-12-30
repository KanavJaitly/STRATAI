"""Third round: compact sets, robot endgame in units of the score spread, playoff seeds. Still 2022-2025 only."""
import json, pickle
from multiprocessing import Pool
from common import *
from stack import Linear
from more import show
X = pickle.load(open(DATA / "frames2.pkl", "rb")); F, U = pickle.load(open(DATA / "feats.pkl", "rb")); N = X[2024]["names"]
def fix(y):
    """own_end was relative to the average climb, which explodes in a game where hardly anyone climbs. Put it in score units."""
    d = load(y); f = dict(X[y]); q = f["A"].copy(); i = N.index("own_end"); rob = np.concatenate([d["rows"][:, 10:13], d["rows"][:, 18:21]], 1); c = np.r_[0, np.cumsum(rob.sum(1))[:-1]]; mean = c / np.maximum(6 * np.arange(len(rob)), 1)
    q[:, i] = q[:, i] * (mean + 1e-3) / np.maximum(U["total"][y][0], 1e-6); f["A"] = np.nan_to_num(q); return y, f
def seeds(y):
    d = load(y); out = np.zeros((len(d["teams"]), 2)); cache = {}
    for i in np.flatnonzero(d["rows"][:, 1] == 0):
        e = d["event"][i]
        if e not in cache:
            p = Path(os.environ["TBA_DIR"]) / f"{e}_alliances.json"; a = json.loads(p.read_text()) if p.exists() else None
            cache[e] = {int("".join(c for c in k[3:] if c.isdigit())): s for s, x in enumerate(a or [], 1) for k in (x.get("picks") or [])}
        for s in (0, 1): v = [cache[e][t] for t in d["teams"][i, 3 * s:3 * s + 3] if t in cache[e]]; out[i, s] = v[0] if v else 0
    return y, out
core = ["z", "total_sum", "slow_sum", "total_top", "total_low", "played", "unsure"]
parts = ["auto_pts", "tele_pts", "end_pts", "auto_sum", "tele_sum", "end_sum", "auto_top", "tele_top"]
S_ = {"core": core, "core+endgame": core + ["own_end"], "compact": core + ["own_end"] + parts, "compact+z_pl": core + ["own_end", "z_pl", "logplayed"] + parts,
      "old set, no age": [n for n in N[:N.index("here")] if n != "age"], "old set": N[:N.index("here")]}
def job(a):
    n, y, C = a; ix = [N.index(c) for c in S_[n]]; return f"{n} C={C}", y, Linear(C, ix).fit([D[x] for x in SEASONS if x < y]).predict(D[y])
if __name__ == "__main__":
    from collections import defaultdict
    D = dict(map(fix, SEASONS)); pickle.dump(D, open(DATA / "frames3.pkl", "wb")); P = defaultdict(dict)
    with Pool(4) as p:
        for n, y, v in p.imap_unordered(job, [(n, y, C) for n in S_ for C in (.0007, .002) for y in (2022, 2023, 2024, 2025)]): P[n][y] = v
        sd = dict(p.map(seeds, (2024, 2025, 2026)))
    pickle.dump(sd, open(DATA / "seeds.pkl", "wb")); P["today"] = {y: D[y]["p"] for y in SEASONS}; show(P, D)
    from sklearn.linear_model import LogisticRegression
    from scipy.special import logit
    def px(y, seeded=True):
        k = ~D[y]["q"] & (D[y]["w"] != 0) & (sd[y] > 0).all(1); a = logit(np.clip(D[y]["p"], 1e-6, 1 - 1e-6)); i, j = N.index("together"), N.index("together_n")
        cols = [a, sd[y][:, 1] - sd[y][:, 0], D[y]["A"][:, i], np.log(sd[y][:, 1].clip(1) / sd[y][:, 0].clip(1))]; return np.stack(cols if seeded else [a], 1)[k], D[y]["w"][k]
    for tr, te in ((2024, 2025), (2025, 2024)):
        print("playoffs, train", tr, "score", te)
        for nm, cs in (("today", None), ("+seed", [0, 1]), ("+seed ratio", [0, 3]), ("+results together", [0, 2]), ("+all", [0, 1, 2, 3])):
            a, w = px(tr); b, v = px(te)
            if cs is None: print("  today", judge(1 / (1 + np.exp(-b[:, 0])), v)); continue
            m = LogisticRegression(C=1, fit_intercept=False).fit(a[:, cs], w > 0); print("  " + nm, judge(m.predict_proba(b[:, cs])[:, 1], v), m.coef_[0].round(3).tolist())
