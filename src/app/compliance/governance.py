"""Ruleset validation and audited updates; evaluation itself remains pure."""
from copy import deepcopy
from decimal import Decimal
import hashlib, json

PROTECTED_FLOORS={"require_approval":True,"require_positive_price":True,"require_positive_quantity":True,
                  "reject_restricted_assets":True,"reject_stale_data":True,"require_valid_kyc":True,
                  "reject_expired_approval":True}
PROTECTED_CEILINGS={"max_var_fraction":1.0,"max_cvar_fraction":1.0,"max_drawdown_fraction":1.0,
                    "max_concentration":1.0,"price_tolerance":0.10}

def ruleset_hash(ruleset):
    canonical=json.dumps(ruleset,sort_keys=True,separators=(",",":"),default=str)
    return "sha256:"+hashlib.sha256(canonical.encode()).hexdigest()

def validate_ruleset(ruleset):
    if not isinstance(ruleset,dict) or not isinstance(ruleset.get("version"),str) or not ruleset["version"]:
        raise ValueError("ruleset requires a version")
    for key,required in PROTECTED_FLOORS.items():
        if ruleset.get(key,required)!=required: raise ValueError(f"protected rule cannot be weakened: {key}")
    for key,value in ruleset.get("limits",{}).items():
        if not isinstance(value,(float,int,Decimal)) or value<0: raise ValueError(f"invalid ruleset limit: {key}")
        if key in PROTECTED_CEILINGS and value>PROTECTED_CEILINGS[key]:
            raise ValueError(f"protected limit cannot be weakened: {key}")
    return True

class RulesetRegistry:
    def __init__(self, initial):
        validate_ruleset(initial); self.current=deepcopy(initial); self.audit=[]
    def update(self, updated, actor, timestamp, session=None):
        validate_ruleset(updated)
        if updated.get("version")==self.current.get("version"): raise ValueError("ruleset version must advance")
        old_hash=ruleset_hash(self.current); new_hash=ruleset_hash(updated)
        entry={"actor":actor,"timestamp":str(timestamp),"previous_hash":old_hash,
               "new_hash":new_hash,"version":updated["version"]}
        if session is not None:
            from app.database.models import RulesetAuditRow
            previous=session.query(RulesetAuditRow).order_by(RulesetAuditRow.id.desc()).first()
            chain_prev=previous.record_hash if previous else "0"*64
            payload={**entry,"previous_version":self.current["version"]}
            canonical=json.dumps(payload,sort_keys=True,separators=(",",":"),default=str)
            digest=hashlib.sha256((chain_prev+canonical).encode()).hexdigest()
            session.add(RulesetAuditRow(version=updated["version"],actor=actor,timestamp=timestamp,
                previous_hash=chain_prev,record_hash=digest,payload=canonical))
            session.flush()
            entry.update(previous_chain_hash=chain_prev,record_hash=digest)
        self.audit.append(entry); self.current=deepcopy(updated)
        return deepcopy(entry)
