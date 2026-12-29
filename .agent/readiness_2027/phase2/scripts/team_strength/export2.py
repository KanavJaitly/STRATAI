import json,os,numpy as np
S='/tmp/stratai_backtest/tba/';R=[];skip={}
for y in(2019,2022,2023,2024,2025,2026):
    for e in json.load(open(S+f'events_{y}.json')):
        f=S+f"{e['key']}_matches.json"
        if e['event_type'] not in(0,1,2,3,4,5) or not os.path.exists(f):continue
        for m in json.load(open(f)):
            r,b=m['alliances']['red'],m['alliances']['blue'];t=m.get('time') or m.get('predicted_time')
            if (r['score'] or -1)<0 and r['score']!=0 or (b['score'] or -1)<0 and b['score']!=0 or not t or not r['team_keys']:skip[y]=skip.get(y,0)+1;continue
            bd=m.get('score_breakdown') or {};rb,bb=bd.get('red') or {},bd.get('blue') or {}
            has='foulPoints' in rb and 'foulPoints' in bb
            num=lambda k:int(''.join(c for c in k[3:] if c.isdigit()))
            R.append((y,t,m['key'],e['key'],m['comp_level']=='qm',r['score'],b['score'],[num(k) for k in r['team_keys']],[num(k) for k in b['team_keys']],has,rb.get('foulPoints') or 0,bb.get('foulPoints') or 0,rb.get('autoPoints') or 0,bb.get('autoPoints') or 0,m.get('winning_alliance') or ''))
R.sort(key=lambda r:(r[0],r[1],r[2]));teams={};ev={}
def pad(a):
    a=[teams.setdefault(x,len(teams)) for x in sorted(a)][:4];return a+[-1]*(4-len(a))
c=list(zip(*R));o=dict(season=c[0],time=np.array(c[1],float),key=c[2],ev=[ev.setdefault(x,len(ev)) for x in c[3]],qual=c[4],sr=c[5],sb=c[6],red=[pad(x) for x in c[7]],blue=[pad(x) for x in c[8]],has=c[9],fr=c[10],fb=c[11],ar=c[12],ab=c[13],win=c[14])
np.savez(S+'../p3/m2.npz',**{k:np.array(v) for k,v in o.items()},teams=np.array(list(teams)))
s=np.array(c[0])
for y in np.unique(s):
    k=s==y;print(y,k.sum(),'breakdown',np.mean(np.array(c[9])[k]).round(4),'foul share',(sum(np.array(c[10])[k])/sum(np.array(c[5])[k])).round(3),'mean',np.mean(np.array(c[5])[k]).round(1))
print(skip)
