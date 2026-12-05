import argparse
import json
from pathlib import Path
import sys
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/"src"))
from app.market.generator import generate_market_data
from app.market.stylized_facts import stylized_facts

if __name__=="__main__":
    parser=argparse.ArgumentParser(); parser.add_argument("--seed",type=int,default=42); parser.add_argument("--days",type=int,default=504)
    parser.add_argument("--scenario",choices=("normal","bull","bear","high_vol","correction","crash","volatility_spike","liquidity_deterioration"))
    parser.add_argument("--report",action="store_true"); args=parser.parse_args()
    path=generate_market_data(args.seed,args.days,args.scenario)
    counts={name:path.regimes.count(name) for name in sorted(set(path.regimes))}
    print(json.dumps({"seed":args.seed,"days":path.days,"assets":len(path.asset_ids),"data_version":path.content_hash,
        "regime_days":counts,"stylized_facts":stylized_facts(path) if args.report else None},indent=2,sort_keys=True))
