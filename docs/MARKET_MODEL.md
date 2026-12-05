# Synthetic market model

## Universe
`configs/asset_universe.yaml` defines 30 instruments: 12 sector-tagged equities, six government bonds, six corporate bonds, a money-market instrument, four ETFs, and cash. Every instrument includes a product-risk band, ADV, spread, impact coefficient, and fee. Bond records include duration, convexity, coupon, yield, and (for corporate issues) credit-spread beta. ETF constituent weights sum to one and reference the same universe.

## Daily factor process
`generate_market_data(seed, days, scenario_override)` simulates an initial mark plus daily bars. A Markov chain selects among normal, bull, bear, high-volatility, correction, crash, volatility-spike, and liquidity-deterioration regimes. The YAML transition matrix controls the stochastic transitions; a caller can instead hold one regime fixed or provide one state per simulated day.

Three correlated factors drive equity returns, yield changes, and credit-spread changes. Each regime supplies its mean, marginal volatility, correlation matrix, and liquidity multiplier. Correlation and factor volatility rise in stress. Innovations use variance-standardized Student-t draws with five degrees of freedom. A simulated stationary GARCH(1,1) recursion clusters volatility. A compound-Poisson Merton jump process adds occasional negative equity-factor jumps.

Equity returns combine configured factor betas and Student-t idiosyncratic noise. Bond total return uses `-D*dy + 0.5*C*dy^2`, coupon accrual, and a pull-to-par term; corporate spread changes add through their configured beta. Money-market value accrues at the current simulated short rate. ETF return is the configured weighted return of its constituent basket plus tracking noise. Cash has zero nominal return.

In stress regimes quoted spreads and impact coefficients increase while ADV decreases. These paths are retained alongside prices so later optimization can price liquidity costs without inventing market depth.

## Point-in-time boundary
The simulator owns the full `MarketPath`. Agents receive a `PointInTimeView` built by copying only rows through day `t`; it retains no reference to the full path. It rejects reads after `t`, returns only prefix history, and hashes the prefix for a data version. The metamorphic test scrambles every price after `t` and checks that a signal computed from the view is unchanged.

## Reproducibility and limits
The seed controls NumPy's generator and the path hash covers prices, returns, factors, yields, liquidity, asset order, and regimes. One 504-day run for seed 42 produced the metrics reported by `scripts/generate_market_data.py --seed 42 --days 504 --report`; these are a reproducibility check, not a calibrated forecast. The model is stylized, has no corporate actions or calendar-specific holidays, and is not fitted to live market data.
