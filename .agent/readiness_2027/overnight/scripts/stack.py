"""Do more signals help? Each season is called by a model trained on earlier seasons only. 2026 is not scored here."""
import pickle, time
from collections import defaultdict
from common import *
from sklearn.ensemble import HistGradientBoostingClassifier
from sklearn.linear_model import LogisticRegression
F, U = pickle.load(open(DATA / "feats.pkl", "rb")); PARTS = [p for p in F]
def history(d):
    """Per match and robot, from earlier matches at the same event: win rate, share of last 3 scores, ranking points, own endgame points."""
    n = len(d["teams"]); out = np.zeros((n, 6, 5)); st = defaultdict(lambda: [0, 0., 0., 0.]); t = d["rows"][:, 0]; w = outcome(d); pend = []; rob = np.concatenate([d["rows"][:, 10:13], d["rows"][:, 18:21]], 1); rp = (red(d, "rp"), blue(d, "rp"))
    met = defaultdict(int); endsum, endn = 0., 1.
    for i in range(n):
        while pend and t[pend[0]] < t[i]:
            j = pend.pop(0)
            for c in range(6):
                s = st[(d["event"][j], d["teams"][j, c])]; s[0] += 1; s[1] += (w[j] if c < 3 else -w[j]); s[2] += rp[c // 3][j]; s[3] += rob[j, c]
            endsum += rob[j].sum(); endn += 6
        for c in range(6):
            s = st.get((d["event"][i], d["teams"][i, c]))
            if s: out[i, c] = s[0], s[1] / (s[0] + 2), s[2] / (s[0] + 2), s[3] / (s[0] + 2) / (endsum / endn + 1e-3), 1
        pend.append(i)
    return out
def frame(y, H):
    d = load(y); cols, names = [], []; p, z = prob(F["total"][y], d); lv = np.log(F["total"][y]["var"].sum(1))
    def anti(name, a, b): cols.append(a - b); names.append(name)
    for part in PARTS:
        v = F[part][y]["val"]; r, b = np.sort(v[:, :3], 1), np.sort(v[:, 3:], 1)
        anti(part + "_sum", r.sum(1), b.sum(1))
        if part in ("total", "auto", "tele", "end", "gives"): anti(part + "_top", r[:, 2], b[:, 2]); anti(part + "_low", r[:, 0], b[:, 0])
    for part in ("auto", "tele", "end", "gives"):  # back in points of the season's own total
        v = F[part][y]["val"]; k = np.nan_to_num(U[part][y][0] / np.maximum(U["total"][y][0], 1e-6)); anti(part + "_pts", v[:, :3].sum(1) * k, v[:, 3:].sum(1) * k)
    for i, nme in enumerate(("won", "rp", "own_end"), 1): anti(nme, H[y][:, :3, i].sum(1), H[y][:, 3:, i].sum(1))
    pl = F["total"][y]["played"]; anti("played", pl[:, :3].sum(1), pl[:, 3:].sum(1)); anti("unsure", F["total"][y]["var"][:, :3].sum(1), F["total"][y]["var"][:, 3:].sum(1))
    nums = d["teams"].astype(float); anti("age", np.log(nums[:, :3]).sum(1), np.log(nums[:, 3:]).sum(1))
    A = np.stack([z] + cols, 1); q = d["rows"][:, 1] > 0
    E = np.stack([lv, pl.sum(1), pl.min(1), q], 1).astype(float)  # the same from both sides
    return dict(A=A, E=E, names=["z"] + names, w=outcome(d), q=q, p=p, z=z, ev=d["event"])
class Linear:
    def __init__(s, C=0.01, cols=None): s.C, s.cols = C, cols
    def x(s, f): A = f["A"][:, s.cols] if s.cols else f["A"]; return A / np.exp(0.5 * (f["E"][:, :1] - 0.0)) if False else A
    def fit(s, fs):
        X = np.concatenate([s.x(f)[(f["w"] != 0) & f["q"]] for f in fs]); y = np.concatenate([f["w"][(f["w"] != 0) & f["q"]] for f in fs]) > 0
        s.sd = X.std(0) + 1e-9; s.m = LogisticRegression(C=s.C, fit_intercept=False, max_iter=2000).fit(X / s.sd, y); return s
    def predict(s, f): return s.m.predict_proba(s.x(f) / s.sd)[:, 1]
class Trees:
    """Seen from both sides, so exactly symmetric; starts from today's odds and may only correct them."""
    def __init__(s, **k): s.k = dict(max_iter=250, learning_rate=0.03, max_leaf_nodes=8, min_samples_leaf=200, l2_regularization=20., random_state=0) | k
    def fit(s, fs):
        X, y = [], []
        for f in fs:
            k = (f["w"] != 0) & f["q"]; X += [np.c_[f["A"][k], f["E"][k]], np.c_[-f["A"][k], f["E"][k]]]; y += [f["w"][k] > 0, f["w"][k] < 0]
        s.m = HistGradientBoostingClassifier(**s.k).fit(np.concatenate(X), np.concatenate(y)); return s
    def predict(s, f): g = lambda a: s.m.decision_function(np.c_[a, f["E"]]); return 1 / (1 + np.exp(-(g(f["A"]) - g(-f["A"])) / 2))
if __name__ == "__main__":
    t0 = time.time(); H = {y: history(load(y)) for y in SEASONS}; D = {y: frame(y, H) for y in SEASONS}; pickle.dump(D, open(DATA / "frames.pkl", "wb")); print("frames", round(time.time() - t0), "s")
    N = D[2024]["names"]; pick = lambda *k: [N.index(x) for x in k]
    M = {"strength only (refit)": lambda: Linear(1., pick("z")), "all, linear": lambda: Linear(.01), "all, linear light": lambda: Linear(.0005),
         "parts only": lambda: Linear(.01, pick("z", "auto_sum", "tele_sum", "end_sum", "total_sum")), "trees": Trees, "trees small": lambda: Trees(max_leaf_nodes=4, max_iter=200), "trees big": lambda: Trees(max_leaf_nodes=24, max_iter=400, learning_rate=.02)}
    P = defaultdict(dict)
    for y in (2022, 2023, 2024, 2025):
        P["today"][y] = D[y]["p"]
        for n, m in M.items(): P[n][y] = m().fit([D[x] for x in SEASONS if x < y]).predict(D[y])
    P["mean linear+trees"] = {y: (P["all, linear"][y] + P["trees"][y]) / 2 for y in P["trees"]}
    for lab, side in (("QUALS", 1), ("PLAYOFFS", 0)):
        print(lab)
        for n, v in P.items():
            js = [judge(p[D[y]["q"] == side], D[y]["w"][D[y]["q"] == side]) for y, p in v.items()]; print(f"  {n:24s}", *(f"{j['acc']:.2f}/{j['brier']:.4f}" for j in js), f" mean {np.mean([j['acc'] for j in js]):.2f}/{np.mean([j['brier'] for j in js]):.4f}")
