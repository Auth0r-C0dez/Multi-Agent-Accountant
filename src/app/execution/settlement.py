from datetime import date, datetime, time, timedelta, timezone

def settlement_date(trade_date: date, business_days=1):
    if business_days<0: raise ValueError("business_days cannot be negative")
    day=trade_date; remaining=business_days
    while remaining:
        day+=timedelta(days=1)
        if day.weekday()<5: remaining-=1
    return day

def settle_due(session, client_id, as_of):
    """Release only due T+1 sale proceeds into settled portfolio cash."""
    from app.database.models import Portfolio, SettlementRow
    timestamp=as_of if isinstance(as_of,datetime) else datetime.combine(as_of,time.max,tzinfo=timezone.utc)
    due=(session.query(SettlementRow).filter_by(client_id=client_id,settled=False)
         .filter(SettlementRow.due_date<=timestamp).order_by(SettlementRow.due_date,SettlementRow.id).all())
    total=0
    if not due:return total
    portfolio=session.query(Portfolio).filter_by(client_id=client_id).with_for_update().one()
    for item in due:
        portfolio.cash+=item.amount; item.settled=True; total+=item.amount
    session.flush()
    return total
