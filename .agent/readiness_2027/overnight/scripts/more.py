"""Second round of ideas on 2022-2025, earlier seasons only. 2026 is still not scored."""
import pickle, time
from collections import defaultdict
from multiprocessing import Pool
from common import *
import stack
from stack import Linear, Trees
from sklearn.neural_network import MLPClassifier
D = pickle.load(open(DATA / "frames.pkl", "rb")); F, U = pickle.load(open(DATA / "feats.pkl", "rb"))
def extra(y):
    d = load(y); n = len(d["teams"]); c = F["total"][y]; val, var, pl = c["val"], c["var"], c["played"]; t = d["rows"][:, 0]; f = D[y]
    s = settings(); own = np.stack([red(d, "score") - s.foul_share * red(d, "foul"), blue(d, "score") - s.foul_share * blue(d, "foul")], 1)
    mean, sd = U["total"][y][1], np.maximum(U["total"][y][0], 1e-6)
    res = (own - mean[:, None]) / sd[:, None] - np.stack([val[:, :3].sum(1), val[:, 3:].sum(1)], 1)  # surprise against what was expected
    here, evs, resid, mate, seen, pend = defaultdict(int), defaultdict(set), defaultdict(list), defaultdict(list), {}, []
    X = np.zeros((n, 6, 7)); together = np.zeros((n, 2, 2)); prior = np.zeros((n, 2))
    for i in range(n):
        while pend and t[pend[0]] < t[i]:
            j = pend.pop(0); e = d["event"][j]
            for k in range(6): T = d["teams"][j, k]; here[e, T] += 1; resid[T].append(res[j, k // 3])
            if not f["q"][j]:
                for a in (0, 1): mate[e, tuple(sorted(d["teams"][j, 3 * a:3 * a + 3])[:2])].append(res[j, a])
        e = d["event"][i]
        for k in range(6):
            T = d["teams"][i, k]; evs[T].add(e); r = resid[T]; X[i, k] = here[e, T], len(evs[T]) == 1, pl[i, k] == 0, np.mean(r[-3:]) if r else 0, np.mean(r[-8:]) if r else 0, np.std(r[-12:]) if len(r) > 3 else .9, np.log1p(pl[i, k])
        for a in (0, 1):
            m = mate.get((e, tuple(sorted(d["teams"][i, 3 * a:3 * a + 3])[:2])), []); together[i, a] = len(m), np.sum(m) / (len(m) + 2)
        pend.append(i)
    cols, names = [], []
    def anti(nm, a, b): cols.append(a - b); names.append(nm)
    for k, nm in enumerate(("here", "first_event", "first_match", "last3", "last8", "swing", "logplayed")): anti(nm, X[:, :3, k].sum(1), X[:, 3:, k].sum(1))
    anti("first_x_value", (X[:, :3, 2] * val[:, :3]).sum(1), (X[:, 3:, 2] * val[:, 3:]).sum(1)); anti("sq", (val[:, :3] ** 2 * np.sign(val[:, :3])).sum(1), (val[:, 3:] ** 2 * np.sign(val[:, 3:])).sum(1))
    anti("rel_sq", val[:, :3].sum(1) * np.abs(val[:, :3].sum(1)), val[:, 3:].sum(1) * np.abs(val[:, 3:].sum(1)))
    anti("together_n", together[:, 0, 0], together[:, 1, 0]); anti("together", together[:, 0, 1], together[:, 1, 1])
    lvl = mean / sd; tot = (val.sum(1)); A = np.stack(cols, 1); E = np.stack([np.nan_to_num(lvl), tot, X[:, :, 0].sum(1), X[:, :, 5].sum(1), X[:, :, 2].sum(1)], 1)
    g = dict(f); g["A"] = np.c_[f["A"], A]; g["E"] = np.c_[f["E"], E]; g["names"] = f["names"] + names
    # a robot's edge scaled by how certain and how large scores are: linear models get interactions
    z = f["z"]; I = np.stack([z * np.nan_to_num(lvl).clip(0, 6), z * np.tanh(tot), z * np.log1p(pl.min(1))], 1); g["A"] = np.c_[g["A"], I]; g["names"] = g["names"] + ["z_lvl", "z_tot", "z_pl"]
    return y, g
class Net:
    def __init__(s, seeds=3, width=(24,), alpha=3., it=25): s.a = seeds, width, alpha, it
    def fit(s, fs):
        X = np.concatenate([np.c_[f["A"], f["E"]][f["q"] & (f["w"] != 0)] for f in fs]); M = np.concatenate([np.c_[-f["A"], f["E"]][f["q"] & (f["w"] != 0)] for f in fs]); y = np.concatenate([f["w"][f["q"] & (f["w"] != 0)] > 0 for f in fs])
        A = np.r_[X, M]; s.mu, s.sd = A.mean(0), A.std(0) + 1e-9; Y = np.r_[y, ~y]; k, w, al, it = s.a; s.m = [MLPClassifier(w, alpha=al, max_iter=it, batch_size=256, learning_rate_init=1e-3, random_state=r).fit((A - s.mu) / s.sd, Y) for r in range(k)]; return s
    def predict(s, f):
        g = lambda a: np.mean([m.predict_proba((np.c_[a, f["E"]] - s.mu) / s.sd)[:, 1] for m in s.m], 0); return (g(f["A"]) + 1 - g(-f["A"])) / 2
def show(P, D, Y=(2022, 2023, 2024, 2025)):
    for lab, side in (("QUALS", 1), ("PLAYOFFS", 0)):
        print(lab)
        for n, v in P.items():
            js = [judge(v[y][D[y]["q"] == side], D[y]["w"][D[y]["q"] == side]) for y in Y]; print(f"  {n:24s}", *(f"{j['acc']:.2f}/{j['brier']:.4f}" for j in js), f" mean {np.mean([j['acc'] for j in js]):.2f}/{np.mean([j['brier'] for j in js]):.4f}")
def job(a):
    n, y, m = a; return n, y, m.fit([X[x] for x in SEASONS if x < y]).predict(X[y])
if __name__ == "__main__":
    with Pool(4) as p: X = dict(p.map(extra, SEASONS))
    pickle.dump(X, open(DATA / "frames2.pkl", "wb")); N = X[2024]["names"]
    M = {"linear old set": Linear(.002, list(range(len(D[2024]["names"])))), "linear": Linear(.002), "linear .0005": Linear(.0005), "trees": Trees(), "trees slow": Trees(max_iter=600, learning_rate=.012, max_leaf_nodes=6), "net": Net(), "net wide": Net(3, (64,), 10., 15)}
    P = defaultdict(dict)
    with Pool(4) as p:
        for n, y, v in p.imap_unordered(job, [(n, y, m) for n, m in M.items() for y in (2022, 2023, 2024, 2025)]): P[n][y] = v
    P["today"] = {y: X[y]["p"] for y in SEASONS}
    for nm, ks in (("lin+trees", ("linear", "trees")), ("lin+trees+net", ("linear", "trees slow", "net"))): P[nm] = {y: np.mean([P[k][y] for k in ks], 0) for y in P["linear"]}
    show(P, X); m = Linear(.002).fit([X[y] for y in SEASONS[:-1]]); print(sorted(((round(float(c), 3), n) for n, c in zip(N, m.m.coef_[0])), key=lambda a: -abs(a[0]))[:28])
    pickle.dump(dict(P), open(DATA / "preds2.pkl", "wb"))
