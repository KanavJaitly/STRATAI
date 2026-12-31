"""One strength per part of the game, from the same filter, each known just before the match. Writes feats.pkl."""
import pickle, dataclasses
from multiprocessing import Pool
from common import *
s = settings()
def clean(d, side): return (red if side else blue)(d, "score") - s.foul_share * (red if side else blue)(d, "foul")
both = lambda f: (lambda d, y: (f(d, 1), f(d, 0)))
g = lambda part: (lambda d, r: (red if r else blue)(d, part))
T = {
 "total": (clean, {}), "auto": (g("auto"), {}), "end": (g("end"), {}),
 "tele": (lambda d, r: clean(d, r) - g("auto")(d, r) - g("end")(d, r), {}),
 "gives": (lambda d, r: (blue if r else red)(d, "foul"), {}),            # penalty points handed to the opponents
 "holds": (lambda d, r: -clean(d, not r), {}),                            # keeps the opponents' score down
 "margin": (lambda d, r: np.clip(clean(d, r) - clean(d, not r), -1e9, 1e9), {}),
 "fast": (clean, dict(match_drift=0.02)), "slow": (clean, dict(match_drift=0.0, event_drift=0.03)),
 "log": (lambda d, r: 100 * np.log1p(np.maximum(clean(d, r), 0) / max(1.0, 30.0)), {}),
}
def one(name):
    f, change = T[name]; return name, chain(both(f), dataclasses.replace(s, **change))
def units(name):
    """How big one unit of a part is, in the season so far (nothing from the match itself)."""
    f, _ = T[name]; out = {}
    for y in SEASONS:
        d = load(y); v = np.stack([f(d, 1), f(d, 0)], 1); n = 2.0 * np.arange(len(v)); a, b = np.r_[0, np.cumsum(v.sum(1))[:-1]], np.r_[0, np.cumsum((v ** 2).sum(1))[:-1]]
        with np.errstate(all="ignore"): sd = np.sqrt(np.maximum(b / n - (a / n) ** 2, 0)); mean = a / n
        out[y] = (np.nan_to_num(sd), np.nan_to_num(mean))
    return name, out
if __name__ == "__main__":
    print(s)
    with Pool(4) as p: F = dict(p.map(one, T, chunksize=1)); U = dict(p.map(units, ["total", "auto", "end", "tele", "gives"]))
    pickle.dump((F, U), open(DATA / "feats.pkl", "wb"))
    for n in T:
        print(f"{n:7s}", *(f"{y}:{judge(prob(F[n][y], load(y))[0][load(y)['rows'][:,1]>0], outcome(load(y))[load(y)['rows'][:,1]>0])['acc']}" for y in SEASONS[1:5]))
