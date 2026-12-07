#internal service authhhh
import hmac

from fastapi import HTTPException, status, Depends
from fastapi.security import HTTPBearer, HTTPAuthorizationCredentials

from app.core.config import settings


bearer_scheme = HTTPBearer(auto_error=False)


def verify_internal_service_token(
    credentials: HTTPAuthorizationCredentials | None = Depends(bearer_scheme)
):
    # 1. Reject requests without a Bearer token.
    if credentials is None:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Missing internal service token"
        )

    # 2. Extract the supplied token.
    supplied_token = credentials.credentials

    # 3. Compare tokens securely.
    is_valid = hmac.compare_digest(
        supplied_token,
        settings.INTERNAL_SERVICE_TOKEN
    )

    # 4. Reject invalid tokens.
    if not is_valid:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid internal service token"
        )

    # 5. Allow the request to continue.
    return True
