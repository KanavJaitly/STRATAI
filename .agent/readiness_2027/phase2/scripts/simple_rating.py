"""From-scratch, score-only live rating: no EPA code, no score breakdown, no Statbotics. Ratings are in units of the
season's score spread so far, so nothing is specific to a game. Settings are chosen on 2024+2025 only; 2026 is scored once."""
import json,re,itertools,math,pickle,sys
import numpy as np
from collections import defaultdict
S='/tmp/stratai_backtest/'; T=S+'tba/'
num=lambda k:int(re.match(r'frc(\d+)',k).group(1)); D={}
for y in(2024,2025,2026):
    L=[]
    for e in json.load(open(T+f'events_{y}.json')):
        if e['event_type'] in(0,1,2,3,4,5):
            for m in json.load(open(T+e['key']+'_matches.json')) or []:
                a=m['alliances']; r,b=a['red']['score'],a['blue']['score']
                if m['time'] and r is not None and b is not None and r>=0 and b>=0:
                    L.append((m['time'],m['key'],[num(k) for k in a['red']['team_keys']],[num(k) for k in a['blue']['team_keys']],r,b,m['comp_level']=='qm'))
    D[y]=sorted(L)
def run(a0,a1,h,carry,elim=1/3,years=(2024,2025,2026),snap=None):
    out={}; prev={}
    for y in years:
        R={t:carry*v for t,v in prev.items()}; n=defaultdict(int); c=s=q=0
        for t,k,rd,bl,r,b,ql in D[y]:
            pr,pb=sum(R.get(x,0) for x in rd),sum(R.get(x,0) for x in bl); out[k]=pr-pb
            if snap is not None: snap[k]={x:R.get(x,0) for x in rd+bl}
            c+=2;s+=r+b;q+=r*r+b*b
            if c<20: continue
            mu=s/c; sd=math.sqrt(max(q/c-mu*mu,1e-9))
            for tm,sc,p in((rd,r,pr),(bl,b,pb)):
                if not tm: continue
                e=((sc-mu)/sd-p)/len(tm)
                for x in tm:
                    R[x]=R.get(x,0)+(a1+(a0-a1)*math.exp(-n[x]/h))*e*(1 if ql else elim)
                    if ql:n[x]+=1
        prev=R
    return out
if __name__=='__main__':
    sys.path.insert(0,'/path/to/STRATAI'); from ml.candidates.win_prob_norm_epa import fit_coefficient
    d=np.load(S+'p2/pred.npz'); y=d['y'];sn=d['season'];mk=d['mk'];ql=d['qual']
    def ll(p,y): p=np.clip(p,1e-6,1-1e-6); return -(y*np.log(p)+(1-y)*np.log(1-p)).mean()
    best=[]
    for a0,a1,h,ca in itertools.product((.35,.5,.7),(.15,.22,.3),(4,8),(.5,.7,.9)):
        o=run(a0,a1,h,ca,years=(2024,2025)); k=sn<2026; x=np.array([o[m] for m in mk[k]]); 
        j=ql[k]&(sn[k]==2024); b=fit_coefficient(list(x[j]),list(map(bool,y[k][j]))); e=ql[k]&(sn[k]==2025)
        best.append((ll(1/(1+np.exp(-b*x[e])),y[k][e]),a0,a1,h,ca,round(b,3)))
    best.sort(); print('chosen on 2024->2025:',best[:3]); _,a0,a1,h,ca,b0=best[0]
    snap={}; o=run(a0,a1,h,ca,snap=snap); x=np.array([o[m] for m in mk]); tr=(sn<2026)&ql; b=fit_coefficient(list(x[tr]),list(map(bool,y[tr]))); print('b 2024+2025',b)
    p=np.where(sn==2026,1/(1+np.exp(-b*x)),1/(1+np.exp(-b0*x)))
    # live EPA with one fitted spread factor (time-ordered)
    l=np.log(np.clip(d['p_live_epa'],1e-9,1-1e-9)/(1-np.clip(d['p_live_epa'],1e-9,1-1e-9))); pc=np.full(len(l),np.nan)
    for ts,trn in((2025,[2024]),(2026,[2024,2025])):
        k=np.isin(sn,trn)&ql; bb=fit_coefficient(list(l[k]),list(map(bool,y[k]))); print('live EPA spread factor for',ts,round(bb,3)); pc[sn==ts]=1/(1+np.exp(-bb*l[sn==ts]))
    z=dict(d); z['p_simple']=p; z['p_live_cal']=pc; np.savez(S+'p2/pred.npz',**z); pickle.dump(snap,open(S+'p2/simple_snap.pkl','wb')); pickle.dump(dict(a0=a0,a1=a1,h=h,carry=ca,b=b),open(S+'p2/simple_cfg.pkl','wb'))
