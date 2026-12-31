import json,sys,time,urllib.request,concurrent.futures as cf,random
ck=json.load(open('/path/to/cookies.json'))['admin']; ck=ck if isinstance(ck,str) else '; '.join(c['name']+'='+c['value'] for c in ck)
def get(port,path):
    t=time.time()
    try:
        r=urllib.request.urlopen(urllib.request.Request(f'http://localhost:{port}{path}',headers={'Cookie':ck}),timeout=300); return r.status,json.load(r),time.time()-t
    except urllib.error.HTTPError as e: return e.code,e.read()[:200],time.time()-t
def one(a):
    port,e=a
    s,b,t=get(port,f'/workspace/prediction-scorecard?event_key={e}')
    if s==404 and b'not_found"' in b: s,b,t=get(port,f'/prediction-scorecard?event_key={e}')
    return port,e,s,b,t
if __name__=='__main__':
    import collections; ev=open('/path/to/events.txt').read().split(); T0=time.time(); R=collections.defaultdict(list); bad=[]; slow=[]
    with cf.ThreadPoolExecutor(2) as p:
        for port,e,s,b,t in p.map(one,[(q,e) for e in ev for q in (8200,8203)]):
            if s!=200: bad.append((port,e,s,b)); continue
            slow.append((round(t,1),e)); R[port,e[:4]]+=[(e,m) for m in b['matches']]
            if time.time()-T0>2400: print('budget reached'); break
    json.dump({f'{k[0]}-{k[1]}':v for k,v in R.items()},open('/path/to/replay.json','w'))
    print(len(bad),'failed',bad[:4]); print('slowest',sorted(slow)[-4:], round(time.time()-T0),'s'); print(next(iter(R.values()))[0])
