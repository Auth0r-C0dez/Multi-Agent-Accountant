from datetime import date, timedelta

def business_days(start: date, count: int):
    if count<0: raise ValueError("count cannot be negative")
    result=[]; day=start
    while len(result)<count:
        if day.weekday()<5: result.append(day)
        day+=timedelta(days=1)
    return result
