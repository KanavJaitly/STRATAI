import pickle
from multiprocessing import Pool
from common import *
s = settings()
def clean(d, y): return red(d, "score") - s.foul_share * red(d, "foul"), blue(d, "score") - s.foul_share * blue(d, "foul")
def ceiling(y):
    """Each qualification match called from every OTHER match of its event, later ones included: not usable, only a ceiling."""
    d = load(y); r, b = clean(d, y); q = d["rows"][:, 1] > 0; edge = {l: np.zeros(len(r)) for l in (1, 3, 8)}
    for e in np.unique(d["event"]):
        k = np.flatnonzero((d["event"] == e) & q); T = d["teams"][k]; ids, ix = np.unique(T, return_inverse=True); ix = ix.reshape(T.shape); n = len(k)
        X = np.zeros((2 * n, len(ids))); rows = np.arange(n)
        for j in range(3): X[rows, ix[:, j]] = 1; X[n + rows, ix[:, 3 + j]] = 1
        Y = np.r_[r[k], b[k]]; Y = (Y - Y.mean()) / (Y.std() + 1e-9)
        for l in edge:
            H = X @ np.linalg.solve(X.T @ X + l * np.eye(len(ids)), X.T); res = Y - H @ Y
            for i in range(n):
                p = [i, n + i]; e2 = np.linalg.solve(np.eye(2) - H[np.ix_(p, p)], res[p]); f = Y[p] - e2; edge[l][k[i]] = f[0] - f[1]
    w = outcome(d); return y, {l: judge(1 / (1 + np.exp(-3 * v[q])), w[q])["acc"] for l, v in edge.items()}
if __name__ == "__main__":
    with Pool(3) as pool:
        job = pool.apply_async(chain, (clean,)); caps = dict(pool.map(ceiling, SEASONS)); base = job.get()
    pickle.dump(base, open(DATA / "base.pkl", "wb"))
    for y in SEASONS:
        d = load(y); p, _ = prob(base[y], d); w = outcome(d); q = d["rows"][:, 1] > 0
        print(y, "today, quals", judge(p[q], w[q]), "playoffs", judge(p[~q], w[~q])["acc"], "| hindsight ceiling", caps[y])
