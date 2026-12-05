import hashlib, json

def record_hash(previous_hash: str, payload: dict) -> str:
    canonical = json.dumps(payload, sort_keys=True, separators=(",", ":"), default=str)
    return hashlib.sha256((previous_hash + canonical).encode()).hexdigest()

def verify_chain(records):
    previous = "0" * 64
    for record in records:
        if record["previous_hash"] != previous or record["record_hash"] != record_hash(previous, record["payload"]):
            return False
        previous = record["record_hash"]
    return True
