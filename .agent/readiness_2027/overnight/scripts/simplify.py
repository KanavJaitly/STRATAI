"""Can the scores-only version lose a signal? 2022-2025 only."""
import pickle
from common import *
from stack import Linear
from final_round import N
D = pickle.load(open(DATA / "frames3.pkl", "rb")); c = ["z", "total_sum", "total_top", "total_low", "played", "unsure"]
for n, s in {"core": c + ["slow_sum"], "one filter": c, **{"- " + x: [k for k in c if k != x] for x in c}, "+logplayed": c + ["logplayed"], "+z_pl": c + ["z_pl"], "+first": c + ["first_match", "first_event"]}.items():
    for C in (.002, 1.) if n in ("core", "one filter") else (.002,):
        r = []
        for y in (2022, 2023, 2024, 2025):
            m = Linear(C, [N.index(k) for k in s]).fit([D[x] for x in SEASONS if x < y]); p = m.predict(D[y]); k = D[y]["q"]; r.append((judge(p[k], D[y]["w"][k]), judge(p[~k], D[y]["w"][~k])))
        print(f"{n:12s} C={C}", *(f"{np.mean([a[i][k] for a in r]):.4f}" for i in (0, 1) for k in ("acc", "brier")), dict(zip(s, (m.m.coef_[0] / m.sd).round(3))) if n in ("core", "one filter") else "")
