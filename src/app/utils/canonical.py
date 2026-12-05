import json

def canonical_json(value):
    return json.dumps(value,sort_keys=True,separators=(",",":"),default=str)
