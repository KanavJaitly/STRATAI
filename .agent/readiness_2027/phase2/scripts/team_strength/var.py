import sys;sys.path.insert(0,'/tmp/stratai_backtest/p3')
from model4 import *;import json;from scipy.optimize import minimize_scalar
dec,y=yv();s=A['season'];q=A['qual'];F=json.load(open('g_foul.json'));P=F['P'];d,v,mn,g=rk(P);V=2*P[4]*(1-P[9])
tr=dec&(s>=2022)&(s<=2025);d0,_=rb();p0=1/(1+np.exp(-2.2033875562817435*d0))
def cal(p,k):
    w=np.maximum(p,1-p);c=(p>.5)==y;return ' '.join(f"{c[k&(w>=a)&(w<a+.1)].mean():.0%}" for a in(.5,.6,.7,.8,.9))
fit=lambda vv,k:minimize_scalar(lambda t:ll(ndtr(t*d[k]/np.sqrt(vv[k])),y[k]),bounds=(.3,3),method='bounded').x
out={'old':p0}
for n,vv in(('cov',v+V),('diag',g+V)):
    t=fit(vv,tr&q);tp=fit(vv,tr&~q);out[n]=np.where(q,ndtr(t*d/np.sqrt(vv)),ndtr(tp*d/np.sqrt(vv)));print(n,'tau',t,'playoff tau',tp)
yrs=[2022,2023,2024,2025]
for n,p in out.items():
    k=tr&q;kp=tr&~q;print(f"{n:5} qual {rep('',p,y,k)[26:]} {cal(p,k)} | playoffs {rep('',p,y,kp)[26:]} {cal(p,kp)}")
