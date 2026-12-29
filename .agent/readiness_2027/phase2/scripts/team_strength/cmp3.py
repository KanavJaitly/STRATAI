import sys;sys.path.insert(0,'/tmp/stratai_backtest/p3')
from model3 import *;import json
dec,y=yv();s=A['season'];Q=A['qual']&dec;d0,mn=rb();p0=1/(1+np.exp(-2.2033875562817435*d0));Z={'old':p0}
for n in sys.argv[2:]:
    F=json.load(open(f'{sys.path[0]}/h_{n}.json'));P=F['P'];d,v,_=rk(P);Z[n]=prob_q(d,v,P,F['tau'])
for yr in map(int,sys.argv[1].split(',')):
    for n,p in Z.items():print(yr,rep(n,p,y,Q&(s==yr)),'  first 3 matches:',rep('',p,y,Q&(s==yr)&(mn<3))[26:])

    pl=~A['qual']&dec&(s==yr)
    for n,p in Z.items():print('   playoffs',rep(n,p,y,pl))
