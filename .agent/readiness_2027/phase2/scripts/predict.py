import sys,pickle,json,math,os,re,time
sys.path.insert(0,'/path/to/STRATAI'); S='/tmp/stratai_backtest/p2/'
import numpy as np, xgboost as xgb
from collections import defaultdict
from ml.candidates.win_prob_norm_epa import match_feature,fit_coefficient
from ml.models.win_prob import _match_input_vector,FEATURE_NAMES
from ml.calibration.calibrator import fit_calibrated_win_prob_model,SymmetricIsotonicCalibrator
from data.config import Settings
from api.ml_loading import load_pinned_win_prob_model
os.chdir('/path/to/STRATAI')
for k,v in re.findall(r'- key: (ML_\w+)\n\s+value: (\S+)',open('render.yaml').read()): os.environ[k]=v
os.environ['DATABASE_URL']='postgresql://x/x'; os.environ['TBA_API_KEY']='x'
rows=pickle.load(open(S+'rows.pkl','rb')); live,meta=pickle.load(open(S+'live.pkl','rb'))
served=load_pinned_win_prob_model(Settings()).model
print('served',type(served).__name__,list(vars(served)))
R=[r for r in rows if r.label!='tie' and r.match_key in live and len(r.red_teams)==3==len(r.blue_teams)]
print(len(rows),'rows',len(R),'scored (ties and non-3v3 left out)')
y=np.array([r.label=='red_win' for r in R]); season=np.array([r.season for r in R]); ev=np.array([r.event_key for r in R])
qual=np.array([r.comp_level=='qualification' for r in R]); week=np.array([meta[r.event_key]['week'] if meta[r.event_key]['week'] is not None else 7 for r in R])
Xf=np.vstack([_match_input_vector(r.red_teams,r.blue_teams) for r in R]); Xb=np.hstack([Xf[:,Xf.shape[1]//2:],Xf[:,:Xf.shape[1]//2]])
def parts(m):
    v=list(vars(m).values()); w=next(x for x in v if hasattr(x,'_booster')); c=next(x for x in v if hasattr(x,'calibrate_many')); return w,c
def batch(m):
    w,c=parts(m); it=(0,w.best_iteration+1) if w.best_iteration is not None else (0,0)
    p=lambda X:w._booster.predict(xgb.DMatrix(X,feature_names=list(FEATURE_NAMES),missing=np.nan),iteration_range=it).astype(float)
    return np.array(c.calibrate_many(list((p(Xf)+1-p(Xb))/2)))
ps=batch(served); idx=np.random.default_rng(1).choice(len(R),400,replace=False)
print('batch vs predict_win_prob max diff',max(abs(ps[i]-served.predict_win_prob(R[i])) for i in idx))
print('swap: max |p(R,B)+p(B,R)-1|',max(abs(served.predict_win_prob(R[i])+served.predict_win_prob(R[i].model_copy(update={'red_teams':R[i].blue_teams,'blue_teams':R[i].red_teams}))-1) for i in idx))
print('order: max change when teams are reordered',max(abs(served.predict_win_prob(R[i])-served.predict_win_prob(R[i].model_copy(update={'red_teams':R[i].red_teams[::-1],'blue_teams':R[i].blue_teams[::-1]}))) for i in idx))
def s3(ts,f):
    v=[f(t) for t in ts]; return None if any(x is None for x in v) else sum(v)
sig=lambda x:1/(1+np.exp(-x))
xe=np.array([np.nan if (q:=match_feature(r)) is None else q for r in R])
xa=np.array([np.nan if (a:=s3(r.red_teams,lambda t:t.average_score)) is None or (b:=s3(r.blue_teams,lambda t:t.average_score)) is None or not r.red_teams[0].score_scale else (a-b)/3/r.red_teams[0].score_scale for r in R])
pl=np.array([live[r.match_key][0] for r in R])
pred={k:np.full(len(R),np.nan) for k in('served','fifty','avg','prior_epa')}; pred['fifty'][:]=.5; pred['live_epa']=pl; pred['served'][season==2026]=ps[season==2026]
t=time.time(); refit=batch(served) # placeholder replaced below
import inspect
from ml.models.win_prob import WinProbXGBModel
sig_=str(inspect.signature(fit_calibrated_win_prob_model)); print(sig_[:300])
tr=[r for r,s in zip(R,season) if s==2024]
m,c,_=fit_calibrated_win_prob_model(WinProbXGBModel,tr,calibrator_factory=SymmetricIsotonicCalibrator)
class Pair: pass
P=Pair(); P.a,P.b=m,c; pred['served'][season==2025]=batch(P)[season==2025]; print('refit on 2024 for the 2025 fold',round(time.time()-t),'s')
for tst,trn in((2025,[2024]),(2026,[2024,2025])):
    for n,x in(('avg',xa),('prior_epa',xe)):
        k=np.isin(season,trn)&~np.isnan(x); b=fit_coefficient(list(x[k]),list(map(bool,y[k]))); j=season==tst; pred[n][j]=sig(b*x[j]); print(tst,n,'b',round(b,4))
np.savez(S+'pred.npz',y=y,season=season,ev=ev,qual=qual,week=week,mk=np.array([r.match_key for r in R]),full=~np.isnan(xe),xa=xa,xe=xe,**{'p_'+k:v for k,v in pred.items()})
