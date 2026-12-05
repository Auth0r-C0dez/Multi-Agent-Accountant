"""Prefix-only agent view; future market rows are not retained by this object."""
import hashlib
import numpy as np

class PointInTimeView:
    def __init__(self, market_data, day):
        if day<0: raise ValueError("day must be nonnegative")
        self.day=int(day)
        # Copy only the prefix into owned buffers; there is no reference to the full MarketPath.
        if hasattr(market_data,"asset_ids") and hasattr(market_data,"prices"):
            if day>market_data.days: raise ValueError("view day exceeds available data")
            self.asset_ids=tuple(market_data.asset_ids)
            self.asset_types={a["id"]:a["type"] for a in market_data.assets}
            self._prices={asset:np.asarray(market_data.prices[:day+1,j],dtype=float).copy()
                          for j,asset in enumerate(self.asset_ids)}
            self._returns={asset:np.asarray(market_data.returns[:day,j],dtype=float).copy()
                           for j,asset in enumerate(self.asset_ids)}
            self.regimes=tuple(market_data.regimes[:day])
            self._spreads={asset:float(market_data.spread_bps[day,j]) for j,asset in enumerate(self.asset_ids)}
            self._adv={asset:float(market_data.adv[day,j]) for j,asset in enumerate(self.asset_ids)}
            self._impact={asset:float(market_data.impact[day,j]) for j,asset in enumerate(self.asset_ids)}
        else:
            self.asset_ids=tuple(market_data)
            self.asset_types={asset:"equity" for asset in self.asset_ids}
            self._prices={asset:np.asarray(values[:day+1],dtype=float).copy() for asset,values in market_data.items()}
            if any(len(values)<=day for values in self._prices.values()): raise ValueError("view day exceeds available data")
            self._returns={asset:np.diff(values)/values[:-1] for asset,values in self._prices.items()}
            self.regimes=()
            self._spreads={}; self._adv={}; self._impact={}
        for values in (*self._prices.values(),*self._returns.values()): values.setflags(write=False)
        h=hashlib.sha256(str(self.day).encode())
        for asset in self.asset_ids:
            h.update(asset.encode()); h.update(self._prices[asset].astype("<f8").tobytes())
            h.update(self._returns[asset].astype("<f8").tobytes())
            h.update(np.asarray([self._spreads.get(asset,0),self._adv.get(asset,0),self._impact.get(asset,0)],dtype="<f8").tobytes())
        h.update("|".join(self.regimes).encode())
        self.data_version=h.hexdigest()

    def _check(self, day):
        requested=self.day if day is None else int(day)
        if requested>self.day: raise ValueError("look-ahead access denied")
        if requested<0: raise ValueError("day must be nonnegative")
        return requested

    def price(self, asset, day=None):
        requested=self._check(day)
        if asset not in self._prices: raise KeyError(asset)
        return float(self._prices[asset][requested])

    def history(self, asset, start=0, end=None):
        final=self.day if end is None else self._check(end)
        if asset not in self._prices: raise KeyError(asset)
        if start<0 or start>final: raise ValueError("invalid history start")
        return self._prices[asset][start:final+1].copy()

    def returns(self, asset):
        if asset not in self._returns: raise KeyError(asset)
        return self._returns[asset].copy()

    @property
    def prices(self):
        return {asset:float(values[-1]) for asset,values in self._prices.items()}

    @property
    def quarantine_inputs(self):
        return {asset:values.copy() for asset,values in self._returns.items()}

    @property
    def liquidity(self):
        return {a:{"spread_bps":self._spreads[a],"adv":self._adv[a],"impact":self._impact[a]}
                for a in self._spreads}
