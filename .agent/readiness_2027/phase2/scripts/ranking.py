import sys,pickle,json,math,os,re,random,statistics
sys.path.insert(0,'/path/to/STRATAI'); S='/tmp/stratai_backtest/'; os.chdir('/path/to/STRATAI')
import numpy as np
for k,v in re.findall(r'- key: (ML_\w+)\n\s+value: (\S+)',open('render.yaml').read()): os.environ[k]=v
os.environ['DATABASE_URL']='postgresql://x/x'; os.environ['TBA_API_KEY']='x'
from data.config import Settings
from api.ml_loading import load_pinned_ranking_model
from ml.backtest.ranking_midpoint import FIRST,LAST,MIDPOINT,decision_snapshots
from ml.backtest.metrics import spearman_correlation,top_k_recall
from ml.candidates.ranking_blend import blend_rating_for_evaluation as blend
rows=pickle.load(open(S+'p2/rows.pkl','rb')); live,meta=pickle.load(open(S+'p2/live.pkl','rb')); simp=pickle.load(open(S+'p2/simple_snap.pkl','rb'))
m=load_pinned_ranking_model(Settings()).model
def ranks(ek):
    d=json.load(open(S+f'tba/{ek}_rankings.json')) or {}; return {int(re.match(r'frc(\d+)',r['team_key']).group(1)):r['rank'] for r in d.get('rankings') or []}
F={'served':lambda s:m.predict_rating(s.features),'prior_epa':lambda s:-1e9 if s.features.epa_total is None else s.features.epa_total,'avg':lambda s:-1e9 if s.features.average_score is None else s.features.average_score,'blend':lambda s:blend(s.features),'live_epa':lambda s:live[s.match_key][4][s.team] if s.match_key in live else -1e9,'simple':lambda s:simp[s.match_key].get(s.team,0)}
rng=random.Random(1)
for y in(2025,2026):
    R=[r for r in rows if r.season==y]
    for nm,rule in(('before first match',FIRST),('halfway',MIDPOINT),('before last match',LAST)):
        sn=decision_snapshots(R,rule); res={k:{} for k in F}; rec={k:[] for k in F}
        for ek,ts in sn.items():
            a=ranks(ek); T=sorted(t for t in ts if t in a)
            if len(T)<12: continue
            for k,f in F.items():
                v={t:f(ts[t]) for t in T}; res[k][ek]=spearman_correlation([v[t] for t in T],[-a[t] for t in T]) or 0.0
                rec[k].append(top_k_recall(sorted(T,key=lambda t:(-v[t],t)),sorted(T,key=lambda t:a[t]),k=8))
        print(y,'(served is IN-SAMPLE)' if y<2026 else '',nm,len(res['served']),'events:',' '.join(f"{k} {statistics.fmean(res[k].values()):.3f}/{statistics.fmean(rec[k]):.2f}" for k in F),end=' ')
        d=[res['simple'][e]-res['served'][e] for e in res['served']]; b=sorted(statistics.fmean(rng.choice(d) for _ in d) for _ in range(1000)); print(f'| simple-served {statistics.fmean(d):+.3f} [{b[25]:+.3f},{b[974]:+.3f}]')
# ratings frozen at the start of each event (site not updating)
d=np.load(S+'p2/pred.npz'); mk=d['mk'];yy=d['y'];sn=d['season'];q=d['qual']; first={}; cfg=pickle.load(open(S+'p2/simple_cfg.pkl','rb'))
order=sorted(rows,key=lambda r:(r.scheduled_time,r.match_key)); fz={}
for r in order:
    for t in r.red_teams+r.blue_teams:
        k=(r.event_key,t.team_number)
        if k not in first and r.match_key in simp: first[k]=simp[r.match_key].get(t.team_number,0)
    fz[r.match_key]=sum(first.get((r.event_key,t.team_number),0) for t in r.red_teams)-sum(first.get((r.event_key,t.team_number),0) for t in r.blue_teams)
x=np.array([fz[k] for k in mk])
from ml.candidates.win_prob_norm_epa import fit_coefficient
j=(sn<2026)&q; b=fit_coefficient(list(x[j]),list(map(bool,yy[j]))); k=(sn==2026)&q; p=1/(1+np.exp(-b*x[k])); print('2026 quals, simple rating FROZEN at event start: acc',round(((p>.5)==yy[k]).mean(),3),'brier',round(((p-yy[k])**2).mean(),4))
