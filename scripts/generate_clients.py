import argparse
import json
from pathlib import Path
import sys
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/"src"))
from decimal import Decimal
from app.database.models import Base, Client, Portfolio, SessionLocal, engine
from app.agents.profiling.generator import generate_client_profiles

def generate(count, initial_cash):
    if count<1 or initial_cash<0: raise ValueError("count must be positive and cash nonnegative")
    Base.metadata.create_all(engine)
    with SessionLocal.begin() as session:
        for index in range(1,count+1):
            client_id=f"client-{index:03d}"
            if session.get(Client,client_id) is None:
                session.add(Client(id=client_id))
                session.flush()
                session.add(Portfolio(id=f"portfolio-{client_id}",client_id=client_id,cash=Decimal(str(initial_cash)),version=0))
    return count

if __name__=="__main__":
    parser=argparse.ArgumentParser(); parser.add_argument("--count",type=int,default=50); parser.add_argument("--initial-cash",type=Decimal,default=Decimal("10000"))
    parser.add_argument("--seed",type=int,default=42); parser.add_argument("--as-of",default="2026-12-05"); parser.add_argument("--output",default="data/generated_clients.json")
    args=parser.parse_args()
    from datetime import date
    profiles=generate_client_profiles(args.seed,args.count,date.fromisoformat(args.as_of))
    target=Path(args.output); target.parent.mkdir(parents=True,exist_ok=True)
    target.write_text(json.dumps(profiles,indent=2),encoding="utf-8")
    print(f"generated profiles: {len(profiles)}; seed={args.seed}; output={target}")
