"""Measured input-shrinkage and turnover-penalty ablation on seeded market data."""
from pathlib import Path
import sys
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/"src"))
import numpy as np
from app.market.generator import generate_market_data

def weights_from_mu(mu):
    values=np.asarray(mu,dtype=float)
    positive=np.maximum(values-float(values.min()),0)+1e-12
    return positive/positive.sum() if positive.sum()>1e-12 else np.ones(len(mu))/len(mu)

def main():
    path=generate_market_data(seed=42,days=504); returns=np.asarray(path.returns,dtype=float)[:, :12]
    rows=[]
    for shrink in (False,True):
      for penalty in (False,True):
        previous=np.ones(12)/12; daily=[]; changes=[]
        for start in range(252,480,20):
            train=returns[start-252:start]; test=returns[start:start+20]
            mu=train.mean(axis=0)
            if shrink:
                centered=mu-mu.mean(); variance=float(np.mean(np.var(train,axis=0,ddof=1))/len(train))
                factor=max(0.0,1.0-(max(len(mu)-2,1)*variance/(float(centered@centered)+1e-18)))
                mu=mu.mean()+factor*centered
            raw=weights_from_mu(mu)
            weights=(0.75*raw+0.25*previous) if penalty else raw
            changes.append(float(np.abs(weights-previous).sum()))
            daily.extend((test@weights).tolist()); previous=weights
        sharpe=float(np.mean(daily)/(np.std(daily,ddof=1)+1e-12)*np.sqrt(252))
        rows.append({"shrinkage":shrink,"out_of_sample_sharpe":sharpe,
                     "turnover_penalty":penalty,"mean_weight_change":float(np.mean(changes))})
    for row in rows: print(row)

if __name__=="__main__": main()
