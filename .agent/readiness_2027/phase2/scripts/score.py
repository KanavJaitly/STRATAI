import numpy as np,json
S='/tmp/stratai_backtest/p2/'; d=np.load(S+'pred.npz'); y=d['y'];sn=d['season'];q=d['qual'];w=d['week'];ev=d['ev'];full=d['full']
N=['served','avg','prior_epa','live_epa','live_cal','simple']
def met(p,y):
    c=np.clip(p,1e-6,1-1e-6); b=np.minimum((p*10).astype(int),9)
    return len(p),np.where(p==.5,.5,(p>.5)==y).mean(),((p-y)**2).mean(),-(y*np.log(c)+(1-y)*np.log(1-c)).mean(),sum((b==i).mean()*abs(p[b==i].mean()-y[b==i].mean()) for i in range(10) if (b==i).any())
def table(t,k,names=N):
    print('\n##',t); 
    for n in names:
        p=d['p_'+n][k]; g=~np.isnan(p); 
        if g.sum()<50: continue
        m=met(p[g],y[k][g]); print(f'{n:10s} n={m[0]:6d} cover={g.mean():.3f} acc={m[1]:.3f} brier={m[2]:.4f} logloss={m[3]:.4f} ece={m[4]:.3f}')
allp=~np.isnan(d['p_served'])&~np.isnan(d['p_avg'])&full
for s in(2025,2026):
    a=sn==s; table(f'{s} quals, same matches for every method',a&q&allp); table(f'{s} playoffs, same matches',a&~q&allp)
    table(f'{s} quals, every match (methods skip what they cannot rate)',a&q); table(f'{s} quals where a team has no EPA',a&q&~full)
    for nm,ws in(('weeks 1-2',(0,1)),('weeks 3-4',(2,3)),('weeks 5-7',(4,5,6)),('championship',(7,))): table(f'{s} quals {nm}, same matches',a&q&allp&np.isin(w,ws),['served','live_cal','simple'])
    k=a&~q; print('\nplayoffs: red wins',round(y[k].mean(),3))
def boot(a,b,k,f,reps=1000):
    r=np.random.default_rng(20261228); e,i=np.unique(ev[k],return_inverse=True); la,lb=f(d['p_'+a][k],y[k]),f(d['p_'+b][k],y[k]); D=np.bincount(i,la-lb);n=np.bincount(i)
    o=[(D[s].sum()/n[s].sum()) for s in(r.integers(0,len(e),len(e)) for _ in range(reps))]; return round((la-lb).mean(),4),np.round(np.percentile(o,[2.5,97.5]),4).tolist()
br=lambda p,y:(p-y)**2
def ll(p,y): c=np.clip(p,1e-6,1-1e-6); return -(y*np.log(c)+(1-y)*np.log(1-c))
print('\nserved minus other; positive = served is worse; 95% range over events')
for s in(2025,2026):
  for t,k in(('quals',(sn==s)&q&allp),('playoffs',(sn==s)&~q&allp)):
    for o in('live_cal','simple'): print(s,t,o,'brier',boot('served',o,k,br),'logloss',boot('served',o,k,ll))
print('\nreliability 2026 quals'); k=(sn==2026)&q
for n in('served','live_cal','simple'):
    p=d['p_'+n][k]; b=np.minimum((p*10).astype(int),9); print(n,[(round(p[b==i].mean(),2),round(y[k][b==i].mean(),2),int((b==i).sum())) for i in range(10)])
