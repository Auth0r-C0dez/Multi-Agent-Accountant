def fallback_chain(candidates, validator):
    for name, candidate in candidates:
        if candidate is not None and validator(candidate): return name, candidate
    return "REVIEW_REQUIRED", None
