S=/tmp/stratai_backtest; c=$1; D=$S/leak$c; mkdir -p $D/tba $D/p2; cp $S/tba/* $D/tba/
python3 -I - $c $D <<'P'
import json,glob,sys
c,D=int(sys.argv[1]),sys.argv[2]; n=0
for f in glob.glob(D+'/tba/2026*_matches.json'):
    ms=json.load(open(f)) or []
    for m in ms:
        if m['time'] and m['time']>=c:
            a=m['alliances']; a['red']['score'],a['blue']['score']=a['blue']['score'],a['red']['score']; b=m.get('score_breakdown')
            if b: b['red'],b['blue']=b['blue'],b['red']
            w=m.get('winning_alliance'); m['winning_alliance']={'red':'blue','blue':'red'}.get(w,w); n+=1
    json.dump(ms,open(f,'w'))
print('cutoff',c,'future results changed',n)
P
sed "s#^S='.*'#S='$D/'; T=S+'tba/'#;s/Pool(4/Pool(2/" $S/p2/build.py > $D/build.py; $S/venv_sk/bin/python $D/build.py | tail -1
$S/venv_sk/bin/python - $c $D <<'P'
import sys,pickle; sys.path.insert(0,'/path/to/STRATAI')
c,D=int(sys.argv[1]),sys.argv[2]; S='/tmp/stratai_backtest/p2/'
a={r.match_key:r for r in pickle.load(open(S+'rows.pkl','rb')) if r.season==2026}; b={r.match_key:r for r in pickle.load(open(D+'/p2/rows.pkl','rb')) if r.season==2026}
la=pickle.load(open(S+'live.pkl','rb'))[0]; lb=pickle.load(open(D+'/p2/live.pkl','rb'))[0]
k=[x for x in a if a[x].scheduled_time.timestamp()<=c]; aft=[x for x in a if a[x].scheduled_time.timestamp()>c]
f=lambda r:(r.red_teams,r.blue_teams)
print('cutoff',c,'| earlier matches',len(k),'app inputs changed',sum(f(a[x])!=f(b[x]) for x in k),'| live EPA changed',sum(la[x]!=lb[x] for x in k if x in la),'| later matches changed (control)',sum(f(a[x])!=f(b[x]) for x in aft),'of',len(aft))
P
