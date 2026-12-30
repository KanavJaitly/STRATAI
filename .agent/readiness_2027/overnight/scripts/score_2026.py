"""The one scoring of 2026 for the choice in FREEZE.md, and how often the app is right when it is very sure."""
import pickle
from common import *
from stack import Linear
from final_round import S_, N
D = pickle.load(open(DATA / "frames3.pkl", "rb")); Y = (2022, 2023, 2024, 2025, 2026); P = {"today": {y: D[y]["p"] for y in Y}}
for n, lab in (("compact+z_pl", "new"), ("core", "new, scores only")):
    ix = [N.index(c) for c in S_[n]]; P[lab] = {}
    for y in Y:
        m = Linear(.002, ix).fit([D[x] for x in SEASONS if x < y]); P[lab][y] = m.predict(D[y])
        flipped = dict(D[y]); flipped["A"] = -D[y]["A"]; assert np.abs(m.predict(flipped) - (1 - P[lab][y])).max() < 1e-12  # colours swapped
def boot(a, b, w, ev, reps=4000):
    k = w != 0; y = w[k] > 0; r = np.random.default_rng(20261230); _, i = np.unique(ev[k], return_inverse=True); n = np.bincount(i); out = []
    for f in (lambda p: 100. * ((p > .5) == y), lambda p: (p - y) ** 2):
        g = np.bincount(i, f(b[k]) - f(a[k])); s = r.integers(0, len(n), (reps, len(n))); x = g[s].sum(1) / n[s].sum(1); out.append((round(g.sum() / n.sum(), 4), np.round(np.percentile(x, [2.5, 97.5]), 4).tolist()))
    return out
for lab, side in (("QUALS", True), ("PLAYOFFS", False)):
    for n, v in P.items():
        k = D[2026]["q"] == side; print(lab, 2026, n, judge(v[2026][k], D[2026]["w"][k]), "" if n == "today" else boot(P["today"][2026][k], v[2026][k], D[2026]["w"][k], D[2026]["ev"][k]))
for n, v in P.items():
    for ys, lab in (((2022, 2023, 2024, 2025), "2022-25"), ((2026,), "2026")):
        p = np.concatenate([v[y][D[y]["q"] & (D[y]["w"] != 0)] for y in ys]); w = np.concatenate([D[y]["w"][D[y]["q"] & (D[y]["w"] != 0)] for y in ys]); c = np.maximum(p, 1 - p); ok = (p > .5) == (w > 0)
        print(f"{n:17s}{lab} said->was", " ".join(f"{100*c[g].mean():.0f}->{100*ok[g].mean():.0f}% ({100*g.mean():.0f}%)" for g in [(c >= a) & (c < a + .1) for a in (.5, .6, .7, .8, .9)]))
        o = np.argsort(-c); cum = np.cumsum(ok[o]) / np.arange(1, len(o) + 1); j = np.flatnonzero(cum >= .9)[-1]; print(f"   most sure matches with 90% right: {100*(j+1)/len(o):.1f}% of matches, chance at least {100*c[o][j]:.0f}%; sure >=80%: {100*(c>=.8).mean():.0f}% of matches, right {100*ok[c>=.8].mean():.1f}%")
f = D[2026]; pl = np.abs(f["E"][:, 2])  # fewest matches played by any robot in the match
for n, v in P.items(): print(n, "2026 by fewest matches played:", *(f"{a}: {judge(v[2026][g], f['w'][g])['acc']}" for a, g in (("0-2", f["q"] & (pl < 3)), ("3-9", f["q"] & (pl >= 3) & (pl < 10)), ("10-19", f["q"] & (pl >= 10) & (pl < 20)), ("20+", f["q"] & (pl >= 20)))))
