import pickle
from common import *
from stack import Linear
from final_round import N
D = pickle.load(open(DATA / "frames3.pkl", "rb")); F, U = pickle.load(open(DATA / "feats.pkl", "rb")); c=[N.index(k) for k in ("z","total_sum","total_top","total_low","played","unsure")]; i=N.index("played")
for cap in (12,25,40,60,999):
    G={}
    for y in SEASONS[:-1]:
        g=dict(D[y]); g["A"]=g["A"].copy(); p=np.minimum(F["total"][y]["played"],cap); g["A"][:,i]=p[:,:3].sum(1)-p[:,3:].sum(1); G[y]=g
    r=[]
    for y in (2022,2023,2024,2025):
        m=Linear(.002,c).fit([G[x] for x in SEASONS if x<y]); p=m.predict(G[y]); k=G[y]["q"]; r.append((judge(p[k],G[y]["w"][k]),judge(p[~k],G[y]["w"][~k])))
    print(cap,*(f"{np.mean([a[j][k] for a in r]):.4f}" for j in (0,1) for k in ("acc","brier")),(m.m.coef_[0]/m.sd).round(3))
