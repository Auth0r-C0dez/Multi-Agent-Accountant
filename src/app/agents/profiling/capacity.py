"""Suitability scoring; this module deliberately accepts no identity fields."""

def calculate_capacity(age, horizon_years, liquidity_ratio, income_stability, max_loss):
    if not 18<=age<=100 or horizon_years<=0 or not 0<=liquidity_ratio or not 0<=income_stability<=1 or not 0<max_loss<=1:
        raise ValueError("invalid capacity inputs")
    age_score=7 if age<40 else 6 if age<55 else 5 if age<65 else 4 if age<75 else 3
    horizon_score=1 if horizon_years<2 else 2 if horizon_years<5 else 4 if horizon_years<10 else 6 if horizon_years<20 else 7
    liquidity_score=1 if liquidity_ratio>=0.50 else 2 if liquidity_ratio>=0.25 else 4 if liquidity_ratio>=0.10 else 5 if liquidity_ratio>=0.05 else 7
    income_score=max(1,min(7,1+round(6*income_stability)))
    loss_score=1 if max_loss<0.05 else 2 if max_loss<0.10 else 3 if max_loss<0.15 else 4 if max_loss<0.20 else 5 if max_loss<0.30 else 6 if max_loss<0.40 else 7
    score=0.10*age_score+0.25*horizon_score+0.20*liquidity_score+0.15*income_score+0.30*loss_score
    return max(1,min(7,int(round(score))))
