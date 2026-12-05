from sqlalchemy import select
from app.database.models import Portfolio

def locked_portfolio(session, client_id):
    return session.execute(select(Portfolio).where(Portfolio.client_id==client_id).with_for_update()).scalar_one_or_none()
