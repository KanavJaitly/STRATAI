import sys;sys.path.insert(0,'/tmp/stratai_backtest/p3')
from model3 import *;from scipy.optimize import minimize,minimize_scalar;import time,json
name,cap=sys.argv[1],int(sys.argv[2])
dec,y=yv();s=A['season'];keep=(s>=2022)&(s<=2025)
for k in A:A[k]=A[k][keep]
dec,y,s=dec[keep],y[keep],s[keep];tr=A['qual']&dec
G=json.load(open(sys.path[0]+'/g_foul.json'))['P'][:12]
pos=[0,1,4,5,6,7,8,13];free=[i for i in((0,1,2,3,4,5,6,8,9,10,12) if name!='nofoul' else (0,1,2,3,4,5,6,8,9,10)) if not(name=='nofoul' and i==12)]
base_=[float(v) for v in G]+[0. if name=='nofoul' else .8,6.]
def D_(x):
    P=list(base_)
    for v,i in zip(x,free):P[i]=math.exp(v) if i in pos else v
    P[3]=min(max(P[3],.2),1.1);P[9]=min(max(P[9],-.8),.8);P[10]=min(max(P[10],0),1);P[11]=20;P[7]=1e9;P[12]=min(max(P[12],0),1.2);return P
def f(x,full=False):
    P=D_(x);d,v,m=rk(P)
    if not np.isfinite(d).all():return 9
    a,b,c=d[tr],v[tr]+2*P[4]*(1-P[9]),y[tr]
    r=minimize_scalar(lambda t:ll(ndtr(t*a/np.sqrt(b)),c),bounds=(.4,2.5),method='bounded',options=dict(xatol=1e-3))
    return (float(r.fun),float(r.x),[float(z) for z in P]) if full else r.fun
x0=np.array([math.log(max(base_[i],1e-3)) if i in pos else base_[i] for i in free]);t=time.time()
def cb(*_):
    if time.time()-t>cap:raise StopIteration
r=minimize(f,x0,method='Nelder-Mead',options=dict(maxfev=10**6,maxiter=10**6,adaptive=True,initial_simplex=np.vstack([x0]+[x0+np.eye(len(x0))[k]*(.5 if i in pos else .12) for k,i in enumerate(free)])),callback=cb)
b=f(r.x,True);json.dump(dict(ll=b[0],tau=b[1],P=b[2]),open(f'{sys.path[0]}/h_{name}.json','w'));print(name,r.nfev,round(b[0],5),round(b[1],3),[round(z,4) for z in b[2]])
