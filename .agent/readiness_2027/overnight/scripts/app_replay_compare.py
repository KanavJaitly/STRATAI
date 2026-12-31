import json,random,collections
d=json.load(open('/path/to/replay.json'))
A={};B={}
for k,v in d.items():
    (A if k[:4]=='8200' else B).update({m['match_key']:m for _,m in v})
assert A.keys()==B.keys(); print(len(A),'matches; left out',collections.Counter(m['left_out'] for m in A.values()),collections.Counter(m['left_out'] for m in B.values()))
def st(D,ks):
    r=[D[k] for k in ks if D[k]['left_out'] is None]; n=len(r); br=sum((m['chance']-m['right'])**2 for m in r)/n; s=[m for m in r if m['chance']>=.8]; h=[m for m in r if m['chance']>=.9]
    return f"right {100*sum(m['right'] for m in r)/n:.2f}% of {n}, brier {br:.4f}, sure>=80%: {100*sum(m['right'] for m in s)/len(s):.1f}% right on {100*len(s)/n:.0f}%, >=90%: {100*sum(m['right'] for m in h)/len(h):.1f}% on {100*len(h)/n:.0f}%"
for y in ('2024','2025','2026'):
    for q in ('qualification','other'):
        ks=[k for k in A if k[:4]==y and (A[k]['competition_level']=='qualification')==(q=='qualification')]
        print(y,q); print('   now',st(A,ks)); print('   v3 ',st(B,ks))
ev=collections.defaultdict(list)
for k in A:
    if k[:4]=='2026' and A[k]['competition_level']=='qualification': ev[k.split('_')[0]].append(k)
acc=lambda D,ks:(lambda r:sum(m['right'] for m in r)/len(r))([D[k] for k in ks if D[k]['left_out'] is None])
diffs=[(acc(B,ks)-acc(A,ks)) for ks in ev.values()]; print('2026 events better/same/worse',sum(x>0 for x in diffs),sum(x==0 for x in diffs),sum(x<0 for x in diffs)); a=sorted((acc(B,ks),e) for e,ks in ev.items()); print(a[:3],a[-3:],'events >=90%:',sum(x[0]>=.9 for x in a),len(a))
ch=[abs((A[k]['chance'] if A[k]['favorite']=='red' else 1-A[k]['chance'])-(B[k]['chance'] if B[k]['favorite']=='red' else 1-B[k]['chance'])) for k in A if A[k]['left_out'] is None and B[k]['left_out'] is None and k[:4]=='2026']; ch.sort(); print('change in shown chance, 2026: median',ch[len(ch)//2],'95th',ch[int(.95*len(ch))],'max',ch[-1])
for e in ('2026njwas','2026njfla','2026mrcmp'): 
    if e in ev: print(e,round(acc(A,ev[e]),3),round(acc(B,ev[e]),3),len(ev[e]))
