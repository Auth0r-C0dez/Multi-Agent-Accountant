import hashlib, json

def cache_key(constraints_hash, market_version, holdings_version):
    raw=json.dumps([constraints_hash,market_version,holdings_version],separators=(",",":"))
    return hashlib.sha256(raw.encode()).hexdigest()
