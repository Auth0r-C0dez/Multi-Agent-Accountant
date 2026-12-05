"""Rolling volatility/drawdown/trend regime classification with dwell hysteresis."""

def classify_regime(volatility_percentile, drawdown, trend, *, high_vol_entry=0.90, high_vol_exit=0.78):
    if drawdown<=-0.25: return "crash"
    if volatility_percentile>=high_vol_entry: return "high_vol"
    if drawdown<=-0.10 and trend<0: return "correction"
    if trend>0 and drawdown>-0.10: return "bull"
    if trend<0 or volatility_percentile>=high_vol_exit: return "bear"
    return "normal"

class RegimeDetector:
    def __init__(self, minimum_dwell_days=5, high_vol_entry=0.90, high_vol_exit=0.78):
        if minimum_dwell_days<1: raise ValueError("minimum dwell must be at least one day")
        if not 0<high_vol_exit<high_vol_entry<1: raise ValueError("regime thresholds must be ordered within (0,1)")
        self.minimum_dwell_days=minimum_dwell_days
        self.high_vol_entry=high_vol_entry
        self.high_vol_exit=high_vol_exit
        self.current=None; self.dwell_days=0; self._candidate=None; self._candidate_days=0

    def update(self, volatility_percentile, drawdown, trend):
        raw=classify_regime(volatility_percentile,drawdown,trend,
            high_vol_entry=self.high_vol_entry,high_vol_exit=self.high_vol_exit)
        if self.current is None:
            self.current=raw; self.dwell_days=1
            return self.current
        if raw==self.current:
            self.dwell_days+=1; self._candidate=None; self._candidate_days=0
            return self.current
        if raw!=self._candidate:
            self._candidate=raw; self._candidate_days=1
        else:
            self._candidate_days+=1
        if self.dwell_days>=self.minimum_dwell_days and self._candidate_days>=self.minimum_dwell_days:
            self.current=raw; self.dwell_days=1; self._candidate=None; self._candidate_days=0
        else:
            self.dwell_days+=1
        return self.current
