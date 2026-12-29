"""Does the strength estimate behind the pick list predict PLAYOFF results? Everything frozen at the last qual match."""
import sys,pickle,json,os
sys.path.insert(0,'/path/to/STRATAI'); S='/tmp/stratai_backtest/'
import numpy as np
from multiprocessing import Pool
from collections import defaultdict
from ml.alliance.estimator import fit_component,EstimatorError
rows=pickle.load(open(S+'p2/rows.pkl','rb')); live=pickle.load(open(S+'p2/live.pkl','rb'))[0]; simp=pickle.load(open(S+'p2/simple_snap.pkl','rb')); E=defaultdict(list)
for r in rows: E[r.event_key].append(r)
def one(ek):
    R=E[ek]; Q=[r for r in R if r.comp_level=='qualification' and len(r.red_teams)==3==len(r.blue_teams)]; P=sorted((r for r in R if r.comp_level!='qualification' and r.label!='tie' and len(r.red_teams)==3==len(r.blue_teams)),key=lambda r:r.scheduled_time)
    if len(Q)<20 or not P: return []
    T=sorted({t.team_number for r in Q for t in r.red_teams+r.blue_teams}); rs=[];y=[]
    for r in Q: rs+=[[t.team_number for t in r.red_teams],[t.team_number for t in r.blue_teams]]; y+=[r.score_red,r.score_blue]
    try: f=fit_component('total',rs,y,T); jt=dict(zip(f.teams,f.mean))
    except EstimatorError: return []
    av=defaultdict(list)
    for a,b in zip(rs,y):
        for t in a: av[t].append(b)
    sm,le,pe={},{},{}
    for r in P:
        for t in r.red_teams+r.blue_teams:
            n=t.team_number
            if n not in sm and r.match_key in live: sm[n]=simp[r.match_key].get(n,0); le[n]=live[r.match_key][4][n]; pe[n]=t.epa_total
    sd=np.std(y); o=[]
    for r in P:
        a,b=[t.team_number for t in r.red_teams],[t.team_number for t in r.blue_teams]
        if any(t not in jt or t not in sm for t in a+b): continue
        d=lambda m:sum(m[t] for t in a)-sum(m[t] for t in b)
        o.append((ek,r.label=='red_win',d(jt)/sd,sum(np.mean(av[t]) for t in a)/3/sd-sum(np.mean(av[t]) for t in b)/3/sd,d(sm),d(le)/sd,d(pe)/sd if all(pe[t] is not None for t in a+b) else np.nan))
    return o
if __name__=='__main__':
    with Pool(4) as p: o=[x for l in p.map(one,sorted(E),chunksize=8) for x in l]
    from ml.candidates.win_prob_norm_epa import fit_coefficient
    ek=np.array([x[0][:4] for x in o]).astype(int); y=np.array([x[1] for x in o]); ev=np.array([x[0] for x in o]); X=np.array([x[2:] for x in o],float); N=['pick-list estimate','average score','simple rating','live EPA','prior-event EPA']; ok=~np.isnan(X).any(1)
    for s,tr in((2025,[2024]),(2026,[2024,2025])):
        k=(ek==s)&ok; print(s,'playoff matches',k.sum(),'| red (higher seed) wins',round(y[k].mean(),3)); 
        for i,n in enumerate(N):
            j=np.isin(ek,tr)&ok; b=fit_coefficient(list(X[j,i]),list(map(bool,y[j]))); p=1/(1+np.exp(-b*X[k,i])); print(f'  {n:20s} acc {((p>.5)==y[k]).mean():.3f} brier {((p-y[k])**2).mean():.4f}')
