import subprocess,json,os,concurrent.futures as cf
S='/tmp/stratai_backtest/tba/';T='https://www.thebluealliance.com/api/v3/'
def g(p,out):
    f=S+out
    if os.path.exists(f) and os.path.getsize(f)>1:return
    for k in range(4):
        r=subprocess.run(['curl','-s','-m','30','--compressed','-w','%{http_code}','-o',f+'.t',T+p],capture_output=True,text=True).stdout
        if r=='200':os.rename(f+'.t',f);return
    return p
J=[]
for y in(2019,2022,2023,2024,2025,2026):
    g(f'events/{y}',f'events_{y}.json')
    J+=[(f"event/{e['key']}/matches",f"{e['key']}_matches.json") for e in json.load(open(S+f'events_{y}.json')) if e['event_type'] in(0,1,2,3,4,5)]
with cf.ThreadPoolExecutor(12) as x:b=[r for r in x.map(lambda j:g(*j),J) if r]
print(len(J),'failed',len(b),b[:3])
