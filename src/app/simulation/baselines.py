"""Baseline strategies, performance metrics, stationary bootstrap CI, and Probabilistic Sharpe Ratio."""
from __future__ import annotations
import math
import numpy as np
from scipy.stats import norm


def _skew_kurtosis(arr: np.ndarray) -> tuple[float, float]:
    n = len(arr)
    if n < 3:
        return 0.0, 3.0
    mu = float(np.mean(arr))
    std = float(np.std(arr, ddof=1))
    if std <= 1e-12:
        return 0.0, 3.0
    z = (arr - mu) / std
    skew = float(np.mean(z ** 3))
    kurt = float(np.mean(z ** 4))
    return skew, kurt


def probabilistic_sharpe_ratio(daily_returns: list[float] | np.ndarray, benchmark_sr: float = 0.0) -> float:
    """Bailey & Lopez de Prado Probabilistic Sharpe Ratio (daily Sharpe scale)."""
    arr = np.asarray(daily_returns, dtype=float)
    n = len(arr)
    if n < 3:
        return 0.5
    std = float(np.std(arr, ddof=1))
    if std <= 1e-12:
        return 0.5 if float(np.mean(arr)) == 0.0 else (1.0 if float(np.mean(arr)) > 0 else 0.0)
    sr_hat = float(np.mean(arr)) / std
    skew, kurt = _skew_kurtosis(arr)
    denom_sq = max(1.0 - skew * sr_hat + ((kurt - 1.0) / 4.0) * (sr_hat ** 2), 1e-12)
    z_stat = (sr_hat - benchmark_sr) * math.sqrt(n - 1) / math.sqrt(denom_sq)
    return float(norm.cdf(z_stat))


def stationary_bootstrap_sharpe_ci(
    daily_returns: list[float] | np.ndarray,
    *,
    n_bootstrap: int = 300,
    mean_block_length: float = 10.0,
    confidence: float = 0.95,
    seed: int = 42,
    trading_days: int = 252,
) -> tuple[float, float]:
    """Politis-Romano stationary bootstrap confidence interval for annualized Sharpe ratio."""
    arr = np.asarray(daily_returns, dtype=float)
    n = len(arr)
    if n < 4:
        return 0.0, 0.0
    rng = np.random.default_rng(seed)
    p_new_block = 1.0 / max(mean_block_length, 1.0)
    sharpes = np.empty(n_bootstrap, dtype=float)
    for b in range(n_bootstrap):
        indices = np.empty(n, dtype=int)
        idx = int(rng.integers(0, n))
        for t in range(n):
            if t > 0:
                if rng.random() < p_new_block:
                    idx = int(rng.integers(0, n))
                else:
                    idx = (idx + 1) % n
            indices[t] = idx
        sample = arr[indices]
        std = float(np.std(sample, ddof=1))
        if std <= 1e-12:
            sharpes[b] = 0.0
        else:
            sharpes[b] = (float(np.mean(sample)) / std) * math.sqrt(trading_days)
    alpha = (1.0 - confidence) / 2.0
    return float(np.quantile(sharpes, alpha)), float(np.quantile(sharpes, 1.0 - alpha))


def compute_performance_metrics(
    daily_returns: list[float] | np.ndarray,
    *,
    turnover: float = 0.0,
    cost_drag: float = 0.0,
    policy_band_adherence: float = 1.0,
    seed: int = 42,
    trading_days: int = 252,
) -> dict:
    arr = np.asarray(daily_returns, dtype=float)
    n = len(arr)
    if n == 0:
        return {
            "cumulative_return": 0.0,
            "annualized_return": 0.0,
            "volatility": 0.0,
            "sharpe": 0.0,
            "sortino": 0.0,
            "calmar": 0.0,
            "max_drawdown": 0.0,
            "turnover": float(turnover),
            "cost_drag": float(cost_drag),
            "policy_band_adherence": float(policy_band_adherence),
            "sharpe_ci_95": [0.0, 0.0],
            "probabilistic_sharpe_ratio": 0.5,
        }
    wealth = np.cumprod(1.0 + arr)
    peaks = np.maximum.accumulate(np.r_[1.0, wealth])
    drawdowns = 1.0 - np.r_[1.0, wealth] / peaks
    max_dd = float(np.max(drawdowns))
    cum_ret = float(wealth[-1] - 1.0)
    ann_ret = float(wealth[-1] ** (trading_days / n) - 1.0) if wealth[-1] > 0 else -1.0
    std = float(np.std(arr, ddof=1)) if n > 1 else 0.0
    vol = std * math.sqrt(trading_days)
    sharpe = (float(np.mean(arr)) / std) * math.sqrt(trading_days) if std > 1e-12 else 0.0

    downside = np.minimum(arr, 0.0)
    down_dev = float(np.sqrt(np.mean(downside ** 2))) * math.sqrt(trading_days)
    sortino = (ann_ret / down_dev) if down_dev > 1e-12 else 0.0
    calmar = (ann_ret / max_dd) if max_dd > 1e-12 else 0.0
    ci_lo, ci_hi = stationary_bootstrap_sharpe_ci(arr, seed=seed, trading_days=trading_days)
    psr = probabilistic_sharpe_ratio(arr)
    return {
        "cumulative_return": cum_ret,
        "annualized_return": ann_ret,
        "volatility": vol,
        "sharpe": float(sharpe),
        "sortino": float(sortino),
        "calmar": float(calmar),
        "max_drawdown": max_dd,
        "turnover": float(turnover),
        "cost_drag": float(cost_drag),
        "policy_band_adherence": float(policy_band_adherence),
        "sharpe_ci_95": [ci_lo, ci_hi],
        "probabilistic_sharpe_ratio": psr,
    }


def compute_baseline_strategies(market_path, trade_assets: list[str], *, seed: int = 42, rebalance_every: int = 21) -> dict[str, dict]:
    """Compute 1/N, 60/40, buy-and-hold, and risk-parity baselines over the exact MarketPath."""
    idx_map = {a: i for i, a in enumerate(market_path.asset_ids)}
    cols = [idx_map[a] for a in trade_assets]
    ret_mat = market_path.returns[:, cols]
    days, n_assets = ret_mat.shape
    asset_meta = {a["id"]: a for a in market_path.assets}
    fee_rates = np.array([float(asset_meta[a].get("fee_bps", 1.0)) / 10000.0 for a in trade_assets], dtype=float)

    eq_indices = [i for i, a in enumerate(trade_assets) if asset_meta[a]["type"] == "equity"]
    gov_indices = [i for i, a in enumerate(trade_assets) if asset_meta[a]["type"] == "government_bond"]
    w_6040 = np.zeros(n_assets, dtype=float)
    if eq_indices and gov_indices:
        for i in eq_indices:
            w_6040[i] = 0.60 / len(eq_indices)
        for i in gov_indices:
            w_6040[i] = 0.40 / len(gov_indices)
    else:
        w_6040[:] = 1.0 / n_assets

    w_equal = np.full(n_assets, 1.0 / n_assets, dtype=float)

    def _run_weights(target_fn, rebalance_days):
        w = target_fn(0).copy()
        daily_rets = np.zeros(days, dtype=float)
        total_turnover = float(np.sum(np.abs(w)))
        total_cost = float(np.sum(w * fee_rates))
        for t in range(days):
            if t > 0 and rebalance_days and (t % rebalance_days == 0):
                new_w = target_fn(t)
                delta = np.abs(new_w - w)
                total_turnover += float(np.sum(delta))
                total_cost += float(np.sum(delta * fee_rates))
                w = new_w.copy()
            r_t = float(ret_mat[t] @ w)
            daily_rets[t] = r_t
            grown = w * (1.0 + ret_mat[t])
            denom = float(np.sum(grown))
            if denom > 0:
                w = grown / denom
        ann_turnover = total_turnover * (252.0 / max(days, 1))
        return compute_performance_metrics(
            daily_rets,
            turnover=ann_turnover,
            cost_drag=total_cost,
            policy_band_adherence=1.0,
            seed=seed,
        )

    def _risk_parity_weights(t):
        if t < 5:
            return w_equal
        window = ret_mat[max(0, t - 20):t]
        vol = np.maximum(np.std(window, axis=0, ddof=1), 1e-6)
        inv = 1.0 / vol
        return inv / inv.sum()

    return {
        "equal_weight_1_over_n": _run_weights(lambda _t: w_equal, rebalance_every),
        "static_60_40": _run_weights(lambda _t: w_6040, rebalance_every),
        "buy_and_hold": _run_weights(lambda _t: w_6040, None),
        "risk_parity": _run_weights(_risk_parity_weights, rebalance_every),
    }
