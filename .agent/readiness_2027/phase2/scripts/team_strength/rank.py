import json,sys,numpy as np,bisect,math
from pathlib import Path
from scipy.stats import spearmanr
sys.path.insert(0,'/path/to/STRATAI')
from scripts.register_team_strength import read_season
from ml.ratings.team_strength import *
from ml.ratings.score_rating import build_seasons,ScoreRatings,ScoredMatch
from scripts.register_score_rating import RATING_SETTINGS
from datetime import datetime,timezone
S=Path('/tmp/stratai_backtest')
M=TeamStrengthModel.load(S/'reg/score_rating/v2/model.json');dt=lambda t:datetime.fromtimestamp(t,timezone.utc)
ms={y:read_season(S/'tba',y) for y in(2024,2025,2026)}
new=BoundStrength(M.store,None,{y:(M.starts[y],SeasonStrengths(M.settings,ms[y],M.starts[y].teams)) for y in ms})
old=ScoreRatings(RATING_SETTINGS,build_seasons(RATING_SETTINGS,{y:[ScoredMatch(m.time,m.key,m.red,m.blue,m.score_red,m.score_blue,m.qualification) for m in v] for y,v in ms.items()}))
for y in ms:
    R={'before':[],'half':[],'end':[]}
    ev={}
    for m in ms[y]:
        if m.qualification:ev.setdefault(m.event,[]).append(m.time)
    for e,t in ev.items():
        f=S/'tba'/f'{e}_rankings.json'
        try:rk={int(''.join(c for c in r['team_key'][3:] if c.isdigit())):r['rank'] for r in json.load(open(f))['rankings']}
        except Exception:continue
        if len(rk)<12:continue
        for k,x in(('before',t[0]),('half',t[len(t)//2]),('end',t[-1]+1)):
            o=[]
            for bk in(old.at,new.rating):
                v={q:(lambda r:r.value if r.seen else -9)(bk(y,q,dt(x))) for q in rk};top=sorted(v,key=lambda q:-v[q])[:8]
                o+=[spearmanr([v[q] for q in rk],[-rk[q] for q in rk])[0],sum(rk[q]<=8 for q in top)/8]
            R[k].append(o)
    for k in R:a=np.nanmean(R[k],0);print(y,k,len(R[k]),'order old %.3f new %.3f | top 8 old %.3f new %.3f'%(a[0],a[2],a[1],a[3]))
