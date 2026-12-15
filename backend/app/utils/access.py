import re
from hashlib import sha256

from fastapi import HTTPException, Security
from fastapi.security import APIKeyHeader

key = APIKeyHeader(
    name="X-Workspace-Key",
    auto_error=False,
    description="Private local workspace capability. Supply 32 random bytes encoded as 64 hex characters.",
)


def workspace(value: str | None = Security(key)):
    if not value or not re.fullmatch("[a-f0-9]{64}", value):
        raise HTTPException(401, "A local workspace key is required")
    return sha256(value.encode()).hexdigest()


def consent(accepted):
    if accepted is not True:
        raise HTTPException(403, "Explicit media permission is required")
