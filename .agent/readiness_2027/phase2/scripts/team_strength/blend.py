import sys;sys.path.insert(0,'/tmp/stratai_backtest/p3')
from model2 import *;import json;from scipy.optimize import minimize
dec,y=yv();s=A['season'];Q=A['qual']&dec;F=json.load(open('g_foul.json'));P=F['P'];V=2*P[4]*(1-P[9])
d,v,mn=rk(P);z0=F['tau']*d/np.sqrt(v+V);d0,_=rb()
X=[z0];ar,ab=D['ar'].astype(float),D['ab'].astype(float);sv=(A['sr'],A['sb'],A['fr'],A['fb'])
def alt(a,b,f1,f2,PP):
    A['sr'],A['sb'],A['fr'],A['fb']=a,b,f1,f2;r=rk(PP);A['sr'],A['sb'],A['fr'],A['fb']=sv;return r[0]/np.sqrt(r[1]+V)
za=alt(ar,ab,sv[2]*0,sv[3]*0,P);P1=list(P);P1[12]=1.;zt=alt(sv[0]-ar,sv[1]-ab,sv[2],sv[3],P1)
Pf=list(P);Pf[5]*=30;zf=alt(*sv,Pf)
cand={'foul':[z0],'+auto':[z0,za],'auto+rest':[za,zt],'+old':[z0,d0],'+fast':[z0,zf],'all':[z0,za,zt,d0,zf]}
early=np.exp(-mn/4)
for n,c in cand.items():
    M=np.stack(c+[k*early for k in c],1);o=[]
    for hold in(2022,2023,2024,2025): # fit on other three, test on the one left out
        t=Q&(s>=2022)&(s<=2025)&(s!=hold);h=Q&(s==hold)
        r=minimize(lambda w:ll(1/(1+np.exp(-M[t]@w)),y[t])+1e-4*w@w,np.r_[1.7,np.zeros(M.shape[1]-1)]);p=1/(1+np.exp(-M@r.x));o.append((np.mean((p[h]>.5)==y[h]),np.mean((p[h]-y[h])**2)))
    print(f'{n:10}',' '.join(f'{a:.4f}/{b:.5f}' for a,b in o),'mean',np.mean(o,0).round(5))
