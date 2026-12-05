import hashlib
import hmac
import json
from app.config import HMAC_SECRET
from app.schemas.contracts import Approval


def sign_approval(fields: dict, secret: str = HMAC_SECRET) -> str:
    if not secret:
        raise ValueError("HMAC secret must be nonempty")
    raw = json.dumps(fields, sort_keys=True, separators=(",", ":"), default=str).encode()
    return hmac.new(secret.encode(), raw, hashlib.sha256).hexdigest()


def verify_approval(approval: Approval, secret: str = HMAC_SECRET) -> bool:
    if not secret:
        return False
    data = approval.model_dump(exclude={"signature"})
    expected = sign_approval(data, secret)
    return hmac.compare_digest(expected, approval.signature)
