import sys;sys.path.insert(0,'/tmp/stratai_backtest/p3')
from model2 import *;import json
dec,y=yv();s=A['season'];Q=A['qual']&dec;d0,mn=rb();p0=1/(1+np.exp(-2.2033875562817435*d0));F=json.load(open('g_foul.json'));P=F['P'];d,v,_=rk(P);p=prob_k(d,v,2*P[4]*(1-P[9]),F['tau'])
def cal(p,k):
    q=np.maximum(p,1-p);w=(p>.5)==y;return ' '.join(f"{a:.0%}:{w[k&(q>=a)&(q<a+.1)].mean():.0%}({(k&(q>=a)&(q<a+.1)).sum()})" for a in(.5,.6,.7,.8,.9))
for lab,k in(('2026 all',Q&(s==2026)),('2026 first3',Q&(s==2026)&(mn<3)),('2026 first6 ',Q&(s==2026)&(mn<6)),('2025 first3',Q&(s==2025)&(mn<3)),('2026 playoffs',~A['qual']&dec&(s==2026)),('playoffs all',~A['qual']&dec)):
    print(rep(lab+' old',p0,y,k),cal(p0,k));print(rep(lab+' new',p,y,k),cal(p,k))
k=Q&(s==2026);rng=np.random.default_rng(1);e=A['ev'][k];df=(((p>.5)==y).astype(float)-((p0>.5)==y))[k];u=np.unique(e);sm=np.array([[df[e==i].sum(),(e==i).sum()] for i in u])
b=[(lambda q:q[:,0].sum()/q[:,1].sum())(sm[rng.integers(0,len(u),len(u))]) for _ in range(4000)];print('2026 acc gain',df.mean(),np.percentile(b,[2.5,97.5]))
