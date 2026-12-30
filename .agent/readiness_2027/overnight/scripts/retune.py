"""Random search around today's filter settings, judged after the version 3 correction, on 2022-2025. Stops at its budget."""
import dataclasses, time, sys
from multiprocessing import Pool
from common import *
from stack import Linear
BUDGET = float(sys.argv[1]) * 60; s0 = settings(); FREE = ["veteran_variance", "new_team_variance", "new_team_value", "carry", "noise", "match_drift", "event_drift", "score_half_life", "playoff_noise", "mean_share", "foul_share", "alliance_correlation"]
SE = SEASONS[:-1]; DD = {y: load(y) for y in SE}
def score(s):
    c = chain(lambda d, y: tuple(f(d, "score") - s.foul_share * f(d, "foul") for f in (red, blue)), s, SE); D = {}
    for y in SE:
        v, r, m = c[y]["val"], c[y]["var"], np.minimum(c[y]["played"], 25); _, z = prob(c[y], DD[y], s, sharp=s0.sharpness)
        side = lambda k: np.stack([v[:, k].sum(1), v[:, k].max(1), m[:, k].sum(1), r[:, k].sum(1)], 1)
        D[y] = dict(A=np.c_[z, side(slice(0, 3)) - side(slice(3, 6))], w=outcome(DD[y]), q=DD[y]["rows"][:, 1] > 0)
    js = []
    for y in SE[1:]:
        p = Linear(.002).fit([D[x] for x in SE if x < y]).predict(D[y]); js.append(judge(p[D[y]["q"]], D[y]["w"][D[y]["q"]]))
    return np.mean([j["logloss"] for j in js]), np.mean([j["acc"] for j in js]), np.mean([j["brier"] for j in js])
def worker(seed):
    r = np.random.default_rng(seed); t0 = time.time(); best, bs, n = score(s0), s0, 1
    while time.time() - t0 < BUDGET:
        c = {k: getattr(bs, k) for k in FREE}
        for k in r.choice(FREE, r.integers(1, 4), replace=False): c[k] = float(c[k] * np.exp(r.normal(0, .25)))
        c["carry"] = min(c["carry"], 1.); c["foul_share"] = min(c["foul_share"], 1.); c["mean_share"] = min(c["mean_share"], 1.)
        try: q = dataclasses.replace(bs, **c); v = score(q); n += 1
        except Exception: continue
        if v[0] < best[0]: best, bs = v, q
    return n, best, bs
if __name__ == "__main__":
    print("today", score(s0), flush=True)
    with Pool(3) as p:
        for n, b, s in p.imap_unordered(worker, range(3)): print(n, "tried; best", b, {k: round(getattr(s, k) / getattr(s0, k), 2) for k in FREE}, flush=True)
