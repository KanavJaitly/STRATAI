"""Which signals carry the gain. Linear stack, earlier seasons only, qualification matches 2022-2025."""
import pickle
from multiprocessing import Pool
from common import *
from stack import Linear, Trees
D = pickle.load(open(DATA / "frames.pkl", "rb")); N = D[2024]["names"]; Y = (2022, 2023, 2024, 2025)
G = {"parts": [n for n in N if n.split("_")[0] in ("auto", "tele", "end")], "gives": [n for n in N if n.startswith("gives")], "holds": ["holds_sum"], "margin": ["margin_sum"],
     "fast/slow": ["fast_sum", "slow_sum"], "log": ["log_sum"], "best/worst": ["total_top", "total_low"], "won": ["won"], "rp": ["rp"], "own_end": ["own_end"], "played/unsure": ["played", "unsure"], "age": ["age"]}
base = ["z", "total_sum"]
def run(j):
    name, cols, C = j; ix = [N.index(c) for c in dict.fromkeys(cols)]; js = []
    for y in Y:
        p = Linear(C, ix).fit([D[x] for x in SEASONS if x < y]).predict(D[y]); q = D[y]["q"]; js.append(judge(p[q], D[y]["w"][q]))
    return f"{name:22s} acc {np.mean([j['acc'] for j in js]):.2f}  brier {np.mean([j['brier'] for j in js]):.4f}   " + " ".join(f"{j['acc']:.2f}" for j in js)
if __name__ == "__main__":
    J = [("base", base, .01), ("all", N, .01)] + [("+ " + g, base + c, .01) for g, c in G.items()] + [("all but " + g, [n for n in N if n not in c], .01) for g, c in G.items()] + [(f"all C={c}", N, c) for c in (1e-4, 3e-4, 1e-3, 3e-3, .1)]
    with Pool(4) as p: print("\n".join(p.map(run, J)))
