#!/usr/bin/env python3
"""Fit of the M2 cap C (docs/quality_gate_proposal.md section 3i, 'Bound'): echo DMOS = a_clip + b min(M2, C), least squares, C = 10..60 dB;
bootstrap over clips within groups (10 000, seed 20261203).  Input: the echo-measure study's per-clip results.csv (rerun, fix A)."""
import sys
import numpy as np, pandas as pd
r=pd.read_csv(sys.argv[1])
r['g']=r.set+'_'+r.rate.astype(str); r['cl']=r.g+'|'+r.pair
Cs=np.arange(10,61)
def fit(d):
    out=[]
    y=d.echo.values; key=d.cl.values
    codes,inv=np.unique(key,return_inverse=True)
    def dm(v): m=np.bincount(inv,v)/np.bincount(inv); return v-m[inv]
    yd=dm(y)
    for C in Cs:
        x=dm(np.minimum(d.m2.values,C)); b=(x@yd)/(x@x); out.append(((yd-b*x)**2).sum())
    i=int(np.argmin(out)); x=dm(np.minimum(d.m2.values,Cs[i])); b=(x@yd)/(x@x)
    return Cs[i],b,np.array(out)
C,b,rss=fit(r); print('C',C,'b',round(b,4)); print('rss by C (every 5):',dict(zip(Cs[::5],np.round(rss[::5],2))))
rng=np.random.default_rng(20261203); bs=[]
groups={g:d for g,d in r.groupby('g')}
cl={g:d.pair.unique() for g,d in groups.items()}
for _ in range(10000):
    parts=[]
    for g,d in groups.items():
        pick=rng.choice(cl[g],len(cl[g]))
        idx=d.set_index('pair')
        for j,p in enumerate(pick):
            s=idx.loc[[p]].reset_index(); s['cl']=g+'|'+p+'#'+str(j); parts.append(s)
    bs.append(fit(pd.concat(parts))[0])

print('bootstrap (10000) C 2.5/50/97.5:',np.percentile(bs,[2.5,50,97.5]))

for g,d in r.groupby('g'):
    m=lambda bld: np.median(np.minimum(d[d.build==bld].m2,C))
    print(g,{bl:round(m(bl),2) for bl in d.build.unique()})
