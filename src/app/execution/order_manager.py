import hashlib

def deterministic_idempotency_key(client_id, asset_id, side, quantity, portfolio_version, signal_id):
    material="|".join(map(str,(client_id,asset_id,side,quantity,portfolio_version,signal_id)))
    return hashlib.sha256(material.encode()).hexdigest()
