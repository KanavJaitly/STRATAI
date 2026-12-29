import numpy as np, math
from numba import njit
D=np.load('/tmp/stratai_backtest/p3/m2.npz')
A={k:D[k] for k in('season','time','qual','sr','sb','red','blue','ev','fr','fb')};KEYS=D['key'];NT=len(D['teams']);TEAMS=D['teams']
@njit(cache=True)
def base(season,qual,sr,sb,red,blue,NT,first,last,decay,carry,pw,mins):
    n=len(season);d=np.zeros(n);r=np.zeros(NT);q=np.zeros(NT);mn=np.zeros(n)
    cs=-1;cnt=0;tot=0.;sq=0.
    for i in range(n):
        if season[i]!=cs:
            if cs>=0:r*=carry
            q[:]=0;cs=season[i];cnt=0;tot=0.;sq=0.
        er=eb=0.;nr=nb=0;m=99
        for t in red[i]:
            if t>=0: er+=r[t];nr+=1;m=min(m,q[t])
        for t in blue[i]:
            if t>=0: eb+=r[t];nb+=1;m=min(m,q[t])
        d[i]=er-eb;mn[i]=m
        cnt+=2;tot+=sr[i]+sb[i];sq+=sr[i]**2+sb[i]**2
        if cnt>=mins:
            mean=tot/cnt;sd=math.sqrt(max(sq/cnt-mean*mean,1e-9));w=1. if qual[i] else pw
            for side,s,e,k in((red[i],sr[i],er,nr),(blue[i],sb[i],eb,nb)):
                for t in side:
                    if t>=0:
                        st=last+(first-last)*math.exp(-q[t]/decay);r[t]+=st*((s-mean)/sd-e)/k*w
                        if qual[i]:q[t]+=1
    return d,mn
# params: 0 prior var veteran,1 prior var rookie,2 rookie mean,3 carry,4 noise var,5 walk var/match,6 event inflation,7 halflife(alliance scores),8 playoff noise mult,9 margin-share rho,10 scale mode mix
@njit(cache=True)
def kal(season,qual,sr,sb,fr,fb,red,blue,ev,NT,NE,P):
    n=len(season);d=np.zeros(n);v=np.zeros(n);mnq=np.zeros(n)
    mu=np.full(NT,P[2]);var=np.full(NT,P[1]);seen=np.zeros(NT);q=np.zeros(NT)
    # event covariance: slot per team in event
    M=80
    slot=np.full(NT,-1);owner=np.full(NT,-1)
    C=np.zeros((NE,M,M));mem=np.full((NE,M),-1);size=np.zeros(NE,np.int64)
    cs=-1;w=0.;m1=0.;m2=0.;dec=0.5**(1/P[7]);oldsd=1.
    idx=np.zeros(8,np.int64);sg=np.zeros(8)
    for i in range(n):
        if season[i]!=cs:
            if cs>=0:
                for t in range(NT):
                    if seen[t]>0: mu[t]*=P[3];var[t]=min(var[t]*P[3]**2+P[0],P[1])
            slot[:]=-1;owner[:]=-1;q[:]=0;cs=season[i];w=0.;m1=0.;m2=0.
        e=ev[i]
        k=0;m=99.
        for a in range(2):
            side=red[i] if a==0 else blue[i]
            for t in side:
                if t<0:continue
                if owner[t]!=e:
                    if owner[t]>=0: var[t]=C[owner[t],slot[t],slot[t]]+P[6]
                    if size[e]>=M: # full: reuse nothing
                        continue
                    s=size[e];size[e]+=1;owner[t]=e;slot[t]=s;mem[e,s]=t
                    C[e,s,:]=0;C[e,:,s]=0;C[e,s,s]=var[t];seen[t]=1
                idx[k]=slot[t];sg[k]=1. if a==0 else -1.;k+=1;m=min(m,q[t])
        mnq[i]=m;Cx=C[e]
        dd=0.;vv=0.
        for a in range(k):
            dd+=sg[a]*mu[mem[e,idx[a]]]
            for b in range(k):vv+=sg[a]*sg[b]*Cx[idx[a],idx[b]]
        d[i]=dd;v[i]=vv
        xr=sr[i]-P[12]*fr[i];xb=sb[i]-P[12]*fb[i]
        for x in(xr,xb):
            w=w*dec+1;m1=m1*dec+x;m2=m2*dec+x*x
        if w<P[11]:continue
        mean=m1/w;sd=math.sqrt(max(m2/w-mean*mean,1e-9))
        sc=max(sd,1e-3)**(1-P[10])*max(mean*.4,1e-3)**P[10]
        R=P[4]*(1. if qual[i] else P[8])
        S=size[e]
        # two correlated observations handled as sum and difference
        for part in range(2):
            y=((xr-mean)-(xb-mean) if part==0 else (xr-mean)+(xb-mean))/sc
            Rn=2*R*(1-P[9]) if part==0 else 2*R*(1+P[9])
            pred=0.;h=np.zeros(S)
            for a in range(k):
                c=sg[a] if part==0 else 1.
                pred+=c*mu[mem[e,idx[a]]]
                for s in range(S):h[s]+=c*Cx[s,idx[a]]
            t2=Rn
            for a in range(k):t2+=(sg[a] if part==0 else 1.)*h[idx[a]]
            z=(y-pred)/math.sqrt(t2);z=max(-P[13],min(P[13],z));g=z/math.sqrt(t2)
            for s in range(S):mu[mem[e,s]]+=0. if owner[mem[e,s]]!=e else h[s]*g
            for s in range(S):
                f=h[s]/t2
                for u in range(S):Cx[s,u]-=f*h[u]
        for a in range(k):
            Cx[idx[a],idx[a]]+=P[5]
            if qual[i]:q[mem[e,idx[a]]]+=1
    return d,v,mnq
def yv():
    dec=A['sr']!=A['sb'];return dec,(A['sr']>A['sb']).astype(float)
from scipy.special import ndtr
def prob_k(d,v,noise,tau):return ndtr(tau*d/np.sqrt(v+noise))
def ll(p,y):p=np.clip(p,1e-6,1-1e-6);return -np.mean(y*np.log(p)+(1-y)*np.log(1-p))
def rep(name,p,y,mask):
    p,y=p[mask],y[mask];return f"{name:26} n={mask.sum()} acc={np.mean((p>.5)==(y>.5)):.4f} brier={np.mean((p-y)**2):.5f} ll={ll(p,y):.5f}"
def rb():return base(A['season'],A['qual'],A['sr'],A['sb'],A['red'],A['blue'],NT,.5,.22,4,.7,1/3,20)
def rk(P):return kal(A['season'],A['qual'],A['sr'].astype(np.float64),A['sb'].astype(np.float64),A['fr'].astype(np.float64),A['fb'].astype(np.float64),A['red'],A['blue'],A['ev'],NT,int(A['ev'].max())+1,np.asarray(P,float))

@njit(cache=True)
def diag(season,qual,sr,sb,fr,fb,red,blue,ev,NT,P):
    n=len(season);d=np.zeros(n);v=np.zeros(n);mnq=np.zeros(n)
    mu=np.full(NT,P[2]);var=np.full(NT,P[1]);seen=np.zeros(NT);q=np.zeros(NT);last=np.full(NT,-1)
    cs=-1;w=0.;m1=0.;m2=0.;dec=0.5**(1/P[7])
    idx=np.zeros(8,np.int64);sg=np.zeros(8)
    for i in range(n):
        if season[i]!=cs:
            if cs>=0:
                for t in range(NT):
                    if seen[t]>0: mu[t]*=P[3];var[t]=min(var[t]*P[3]**2+P[0],P[1])
            q[:]=0;last[:]=-1;cs=season[i];w=0.;m1=0.;m2=0.
        k=0;m=99.
        for a in range(2):
            side=red[i] if a==0 else blue[i]
            for t in side:
                if t<0:continue
                if last[t]!=ev[i]:
                    if last[t]>=0:var[t]+=P[6]
                    last[t]=ev[i]
                idx[k]=t;sg[k]=1. if a==0 else -1.;k+=1;m=min(m,q[t])
        mnq[i]=m;dd=0.;vv=0.
        for a in range(k):dd+=sg[a]*mu[idx[a]];vv+=var[idx[a]]
        d[i]=dd;v[i]=vv
        xr=sr[i]-P[12]*fr[i];xb=sb[i]-P[12]*fb[i]
        for x in(xr,xb):w=w*dec+1;m1=m1*dec+x;m2=m2*dec+x*x
        if w<P[11]:continue
        mean=m1/w;sd=math.sqrt(max(m2/w-mean*mean,1e-9))
        sc=max(sd,1e-3)**(1-P[10])*max(mean*.4,1e-3)**P[10]
        R=P[4]*(1. if qual[i] else P[8])
        for part in range(2):
            y=((xr-mean)-(xb-mean) if part==0 else (xr-mean)+(xb-mean))/sc
            t2=2*R*(1-P[9]) if part==0 else 2*R*(1+P[9])
            pred=0.
            for a in range(k):
                c=sg[a] if part==0 else 1.
                pred+=c*mu[idx[a]];t2+=var[idx[a]]
            z=(y-pred)/math.sqrt(t2);z=max(-P[13],min(P[13],z));g=z/math.sqrt(t2)
            for a in range(k):
                c=sg[a] if part==0 else 1.;t=idx[a]
                mu[t]+=c*var[t]*g;var[t]-=var[t]**2/t2
        for a in range(k):
            var[idx[a]]+=P[5]
            seen[idx[a]]=1
            if qual[i]:q[idx[a]]+=1
    return d,v,mnq
def rk(P):return diag(A['season'],A['qual'],A['sr'].astype(np.float64),A['sb'].astype(np.float64),A['fr'].astype(np.float64),A['fb'].astype(np.float64),A['red'],A['blue'],A['ev'],NT,np.asarray(P,float))
def prob_q(d,v,P,tau):return ndtr(tau*d/np.sqrt(v+2*P[4]*(1-P[9])*np.where(A['qual'],1.,P[8])))
