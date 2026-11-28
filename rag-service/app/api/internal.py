from fastapi import APIRouter, Depends

from app.core.security import verify_internal_service_token

router = APIRouter()


@router.get("/auth-check")
def internal_auth_check(
    authenticated: bool = Depends(verify_internal_service_token)
):
    return {
        "status": "authenticated",
        "message": "Internal service authentication successful"
    }