from pathlib import Path
import sys
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/"src"))
from decimal import Decimal
from app.database.models import Base, Client, Portfolio, SessionLocal, engine

def seed():
    Base.metadata.create_all(engine)
    with SessionLocal.begin() as session:
        client=session.get(Client,"sample-client")
        if client is None:
            session.add(Client(id="sample-client"))
            session.flush()
            session.add(Portfolio(id="sample-portfolio",client_id="sample-client",cash=Decimal("10000"),version=0))
    return "seeded sample-client"

if __name__=="__main__": print(seed())
