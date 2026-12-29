"""Rebuild every 2024-2026 match's inputs as known at its scheduled start, with StratAI's own feature code.
Raw TBA JSON only. EPA = StratAI's engine (Statbotics is down). No database."""
import sys,json,pickle,re,time,os,math
from collections import defaultdict
from datetime import datetime,timezone
from multiprocessing import Pool
sys.path.insert(0,'/path/to/STRATAI')
from ml.ratings.epa.inputs import SeasonInput
from ml.ratings.reader import CanonicalMatch,event_input_from_payload,match_input_from_payload,ReaderIssue
from ml.ratings.epa.season import run_season
from ml.ratings.chain import prior_from_results,team_districts_from_events
from ml.ratings.provider import StrataiPointInTimeEpa,StrataiTeamEventValue,TeamEventFacts
from ml.features.scale import ScaleLookup,_Timeline
from ml.features.assembler import EventHistory,_build_team_features
from ml.dataset.builder import TrainingRow
S='/tmp/stratai_backtest/'; T=S+'tba/'
UTC=timezone.utc; ts=lambda t: datetime.fromtimestamp(t,UTC)
num=lambda k:int(re.match(r'frc(\d+)',k).group(1))
LEVEL={'qm':'qualification','ef':'eighthfinal','qf':'quarterfinal','sf':'semifinal','f':'final'}
def load(y):
    ev=[e for e in json.load(open(T+f'events_{y}.json')) if e['event_type'] in (0,1,2,3,4,5)]
    return ev,{e['key']:(json.load(open(T+e['key']+'_matches.json')) or []) for e in ev}
def sc(v): return v if isinstance(v,int) and v>=0 else None
def hist(ek,ms):
    s,a=defaultdict(list),defaultdict(list)
    for m in sorted((m for m in ms if m['time']),key=lambda m:(m['time'],m['key'])):
        r,b=sc(m['alliances']['red']['score']),sc(m['alliances']['blue']['score']); t=ts(m['time'])
        for c in('red','blue'):
            for k in m['alliances'][c]['team_keys']:
                n=num(k)
                if n==0: continue
                s[n].append((t,c,r,b))
                if (r if c=='red' else b) is not None: a[n].append((t,int(ek[:4]),(m.get('score_breakdown') or {}).get(c)))
    return EventHistory(ek,dict(s),dict(a),{})
def init(p): global G; G=pickle.load(open(p,'rb'))
def one(ek):
    values,facts,tl,seasons=G; y=int(ek[:4]); ms=json.load(open(T+ek+'_matches.json')) or []
    sl=ScaleLookup(None); sl._timelines=tl; sl._event_seasons=seasons
    pr=StrataiPointInTimeEpa(values,facts,{}); h=hist(ek,ms); out=[];skip=defaultdict(int)
    from ml.features.score_breakdown import leave_out_malformed_breakdowns
    with leave_out_malformed_breakdowns():
      for m in ms:
        r,b=sc(m['alliances']['red']['score']),sc(m['alliances']['blue']['score'])
        if not m['time']: skip['no_time']+=1; continue
        if r is None or b is None: skip['unplayed']+=1; continue
        if any(m['alliances'][c]['dq_team_keys'] for c in('red','blue')): skip['dq']+=1; continue
        w=m.get('winning_alliance') or ('red' if r>b else 'blue' if b>r else '')
        f={c:[_build_team_features(None,num(k),ek,ts(m['time']),epa_provider=pr,scale_lookup=sl,history=h)
              for k in m['alliances'][c]['team_keys'] if num(k)] for c in('red','blue')}
        out.append(TrainingRow(match_key=m['key'],event_key=ek,season=y,comp_level=LEVEL[m['comp_level']],set_number=m['set_number'],
          match_number=m['match_number'],scheduled_time=ts(m['time']),label={'red':'red_win','blue':'blue_win','':'tie'}[w],
          score_margin=r-b,score_red=r,score_blue=b,red_teams=f['red'],blue_teams=f['blue'],dq_status_known=True))
    return ek,out,dict(skip)
if __name__=='__main__':
    t0=time.time(); res=[]; facts=defaultdict(list); tl={}; seasons={}; live={}; meta={}
    for y in(2024,2025,2026):
        ev,M=load(y); eis=[x for x in(event_input_from_payload(e['key'],e) for e in ev) if not isinstance(x,ReaderIssue)]
        mis=[];bad=0
        for e in ev:
            for m in M[e['key']]:
                A=m['alliances']; c=CanonicalMatch(m['key'],e['key'],m['time'],sc(A['red']['score']),sc(A['blue']['score']),
                    *(tuple(sorted(num(k) for k in A[x]['team_keys'])) for x in('red','blue')))
                x=match_input_from_payload(c,m)[0]
                if x is None: bad+=1
                else: mis.append(x)
        si=SeasonInput(season=y,events=tuple(eis),matches=tuple(mis),prior=prior_from_results(y,res))
        si=si.model_copy(update={'team_districts':team_districts_from_events(si)[0]})
        r=run_season(si); res.append(r)
        for rec in r.records: live[rec.match_key]=(rec.win_prob,rec.red_score,rec.blue_score,rec.week,{t:v[0] for t,v in rec.pre.items()})
        rows=[]
        for e in ev:
            seasons[e['key']]=y; last={}; meta[e['key']]={'week':e['week'],'type':e['event_type']}; teams=set()
            for m in M[e['key']]:
                rs,bs=sc(m['alliances']['red']['score']),sc(m['alliances']['blue']['score'])
                if m['time'] and rs is not None and bs is not None: rows.append((ts(m['time']),rs,bs,m['key']))
                for c,own in(('red',rs),('blue',bs)):
                    for k in m['alliances'][c]['team_keys']:
                        n=num(k)
                        if n==0: continue
                        teams.add(n)
                        if own is not None and m['time']: last[n]=max(last.get(n,0),m['time'])
            end=datetime.fromisoformat(e['end_date']).replace(tzinfo=UTC)
            for n in teams: facts[n].append(TeamEventFacts(e['key'],end,ts(last[n]) if n in last else None))
        rows.sort(key=lambda q:(q[0],q[3])); tl[y]=_Timeline([q[:3] for q in rows])
        print(y,len(ev),'events',len(mis),'matches',bad,'unreadable; engine records',len(r.records),round(time.time()-t0),'s',flush=True)
    values={(e.team,e.event_key):StrataiTeamEventValue(e.epa,e.components['auto_epa'],e.components['teleop_epa'],e.components['endgame_epa'],e.available_at,e.epa_is_season_end) for r in res for e in r.team_events}
    pickle.dump((values,dict(facts),tl,seasons),open(S+'p2/shared.pkl','wb')); pickle.dump((live,meta),open(S+'p2/live.pkl','wb'))
    with Pool(4,init,(S+'p2/shared.pkl',)) as p: got=p.map(one,sorted(seasons),chunksize=8)
    rows=[r for _,o,_ in got for r in o]; sk=defaultdict(int)
    for _,_,s in got:
        for k,v in s.items(): sk[k]+=v
    pickle.dump(rows,open(S+'p2/rows.pkl','wb')); print(len(rows),'rows; excluded',dict(sk),round(time.time()-t0),'s')
