import hashlib, json

def order_hash(order):
    data=order.model_dump(mode="json",exclude={"order_hash"})
    canonical=json.dumps(data,sort_keys=True,separators=(",",":"))
    return hashlib.sha256(canonical.encode()).hexdigest()
