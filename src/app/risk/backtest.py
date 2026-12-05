from app.risk.engine import var_backtest


def kupiec_test(exceptions, observations, expected_rate=0.05):
    if observations <= 0 or exceptions < 0 or exceptions > observations or not 0 < expected_rate < 1:
        raise ValueError("invalid backtest inputs")
    return var_backtest(
        [-1.0 if i < exceptions else 0.0 for i in range(observations)],
        [0.5] * observations,
        expected_rate,
    )


def christoffersen_test(exceptions_sequence, expected_rate=0.05):
    if not exceptions_sequence or not 0 < expected_rate < 1:
        raise ValueError("invalid backtest inputs")
    returns = [-1.0 if int(flag) else 0.0 for flag in exceptions_sequence]
    forecasts = [0.5] * len(returns)
    return var_backtest(returns, forecasts, expected_rate=expected_rate)
