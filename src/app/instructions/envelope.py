from __future__ import annotations
import math
from app.instructions.schema import AgentParameters, ClampedAdjustment, FORBIDDEN_OVERRIDE_KEYS

PARAMETER_ENVELOPES: dict[str, tuple[float | int, float | int, type]] = {
    "rebalance_threshold": (0.01, 0.25, float),
    "lambda_multiplier": (0.25, 4.0, float),
    "turnover_cap": (0.01, 0.50, float),
    "regime_hysteresis_days": (1, 30, int),
}


def clamp_with_report(values: dict | None) -> tuple[dict, list[ClampedAdjustment]]:
    if values is None:
        values = {}
    if not isinstance(values, dict):
        raise ValueError("instruction front matter must be a mapping")
    for key in values:
        if key in FORBIDDEN_OVERRIDE_KEYS:
            raise ValueError(f"protected compliance invariant cannot be overridden: {key}")
        if key not in PARAMETER_ENVELOPES:
            raise ValueError(f"unknown instruction parameter: {key}")

    defaults = AgentParameters().model_dump()
    clamped_out: dict = {}
    adjustments: list[ClampedAdjustment] = []
    for key, (lo, hi, typ) in PARAMETER_ENVELOPES.items():
        raw = values.get(key, defaults[key])
        if isinstance(raw, bool) or not isinstance(raw, (int, float)):
            raise ValueError(f"parameter '{key}' must be numeric")
        num = float(raw)
        if not math.isfinite(num):
            raise ValueError(f"parameter '{key}' must be finite")
        bounded = max(float(lo), min(float(hi), num))
        final_val = int(round(bounded)) if typ is int else float(bounded)
        if final_val != raw:
            adjustments.append(
                ClampedAdjustment(
                    field=key,
                    requested=int(raw) if typ is int and isinstance(raw, int) else float(raw),
                    clamped=final_val,
                    minimum=lo,
                    maximum=hi,
                )
            )
        clamped_out[key] = final_val
    validated = AgentParameters.model_validate(clamped_out).model_dump()
    return validated, adjustments


def clamp_parameters(values: dict | None) -> dict:
    clamped, _ = clamp_with_report(values)
    return clamped
