from app.database.audit_chain import record_hash, verify_chain

def test_hash_chain_detects_tampering():
    payload={"a":1}; first=record_hash("0"*64,payload)
    assert verify_chain([{"payload":payload,"previous_hash":"0"*64,"record_hash":first}])
    assert not verify_chain([{"payload":{"a":2},"previous_hash":"0"*64,"record_hash":first}])
