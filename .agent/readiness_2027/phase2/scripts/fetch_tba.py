import subprocess,json,os,concurrent.futures as cf,time
S='/tmp/stratai_backtest/tba/'; T='https://www.thebluealliance.com/api/v3/'
def g(p,out):
    f=S+out
    if os.path.exists(f) and os.path.getsize(f)>1: return 0
    for k in range(4):
        r=subprocess.run(['curl','-s','-m','40','--compressed','-w','%{http_code}','-o',f,T+p],capture_output=True,text=True).stdout
        if r=='200': return 0
        if os.path.exists(f): os.remove(f)
        time.sleep(2*(k+1))
    return p
bad=[]; jobs=[]
for y in (2024,2025,2026):
    bad.append(g(f'events/{y}',f'events_{y}.json'))
    for e in json.load(open(S+f'events_{y}.json')):
        if e['event_type'] in (0,1,2,3,4,5): jobs+=[(f"event/{e['key']}/{x}",f"{e['key']}_{x}.json") for x in ('matches','rankings','alliances')]
t=time.time()
with cf.ThreadPoolExecutor(12) as ex: bad+=[b for b in ex.map(lambda j:g(*j),jobs) if b]
print(len(jobs),'files',round(time.time()-t),'s failed',[b for b in bad if b][:10])
