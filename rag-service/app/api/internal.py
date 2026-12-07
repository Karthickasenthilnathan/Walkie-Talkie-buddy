from fastapi import APIRouter, Depends
from uuid import UUID
from fastapi import HTTPException
from pydantic import BaseModel, Field
from app.services.query_service import prepare_repository_query
from app.services.llm_service import generate_response

from app.services.device_registration import register_device
from app.tasks.indexing import process_local_indexing_job

from pydantic import BaseModel
from sqlalchemy import text
from sqlalchemy.orm import Session
from app.services.device_auth import authenticate_device
from app.services.indexing_jobs import create_local_indexing_job

from app.core.security import verify_internal_service_token


from app.core.database import get_db, set_user_context
from app.services.device_registration import register_device
from sqlalchemy.exc import IntegrityError

router = APIRouter()

class UserContextRequest(BaseModel):
    user_id: UUID

class DeviceRegistrationRequest(BaseModel):
    user_id: UUID
    full_name: str = Field(min_length=3, max_length=255)
    device_name: str = Field(min_length=1, max_length=255)
class LocalSyncRequest(BaseModel): 
    user_id: UUID
    repository_id: UUID
    device_token: str = Field(min_length=1, max_length=512)
    event: dict
class QueryRequest(BaseModel):
    user_id: UUID
    repository_id: UUID | None = None
    full_name: str | None = Field(
        default=None,
        min_length=3,
        max_length=255,
    )
    question: str = Field(min_length=1, max_length=4000)
@router.get("/auth-check")
def internal_auth_check(
    authenticated: bool = Depends(verify_internal_service_token)
):
    return {
        "status": "authenticated",
        "message": "Internal service authentication successful"
    }
@router.post("/user-context-check")
def user_context_check(
    payload: UserContextRequest,
    authenticated: bool = Depends(verify_internal_service_token),
    db: Session = Depends(get_db)
):
    with db.begin():
        set_user_context(db, payload.user_id)

        current_user_id = db.execute(
            text("SELECT rag.current_user_id()")
        ).scalar_one()

    return {
        "status": "success",
        "authenticated_user_id": str(current_user_id)
    }
print("[RAG] Device registration endpoint reached", flush=True)
@router.post("/devices/register")
def register_device_endpoint(
    payload: DeviceRegistrationRequest,
    authenticated: bool = Depends(verify_internal_service_token),
    db: Session = Depends(get_db),
):
    try:
        with db.begin():
            set_user_context(db, payload.user_id)

            result = register_device(
                db=db,
                user_id=payload.user_id,
                full_name=payload.full_name,
                device_name=payload.device_name,
            )

        return {
            "status": "success",
            **result,
        }

    except PermissionError as error:
        raise HTTPException(
            status_code=403,
            detail=str(error),
        )
    except IntegrityError:
        raise HTTPException(
            status_code=409,
            detail="Repository already exists or registration conflicts with existing data.",
        )


@router.post("/sync/local-change")
def sync_local_change(
    payload: LocalSyncRequest,
    authenticated: bool = Depends(verify_internal_service_token),
    db: Session = Depends(get_db),
):
    try:
        # Basic payload size protection.
        content = payload.event.get("content", "")

        if isinstance(content, str) and len(content.encode("utf-8")) > 1_000_000:
            raise HTTPException(
                status_code=413,
                detail="File content exceeds the 1 MB sync limit.",
            )

        # 1. Persist the indexing job.
        with db.begin():
            set_user_context(db, payload.user_id)

            device_id = authenticate_device(
                db=db,
                user_id=payload.user_id,
                device_token=payload.device_token,
                repository_id=payload.repository_id,
            )

            job_id = create_local_indexing_job(
                db=db,
                user_id=payload.user_id,
                device_id=device_id,
                repository_id=payload.repository_id,
                event=payload.event,
            )

        # 2. Dispatch ONLY after the transaction commits.
        celery_result = process_local_indexing_job.delay(
            str(job_id)
        )

        return {
            "status": "queued",
            "job_id": str(job_id),
            "celery_task_id": celery_result.id,
            "message": "Local change persisted and indexing task dispatched.",
        }

    except PermissionError as error:
        raise HTTPException(
            status_code=403,
            detail=str(error),
        )

    except ValueError as error:
        raise HTTPException(
            status_code=400,
            detail=str(error),
        )

    except IntegrityError:
        raise HTTPException(
            status_code=409,
            detail="Could not persist the indexing job.",
        )

    except Exception as error:
        raise HTTPException(
            status_code=503,
            detail=f"Indexing task dispatch failed: {str(error)}",
        )

@router.post("/query")
def validate_rag_query(
    payload: QueryRequest,
    authenticated: bool = Depends(verify_internal_service_token),
    db: Session = Depends(get_db),
):
    question = payload.question.strip()

    if not question:
        raise HTTPException(
            status_code=400,
            detail="Question cannot be empty.",
        )
    if (payload.repository_id is None) == (payload.full_name is None):
        raise HTTPException(
        status_code=400,
        detail="Provide exactly one of repository_id or full_name.",
    )

    if payload.full_name is not None and not payload.full_name.strip():
        raise HTTPException(
        status_code=400,
        detail="Repository name cannot be empty.",
    )
    try:
        # Phase 1: Validate access and prepare repository context.
        # All RLS-protected database operations happen in this
        # same transaction.
        with db.begin():
            set_user_context(db, payload.user_id)

            if payload.repository_id is not None:
                repository = db.execute(
                text("""
            SELECT
                r.id,
                r.full_name,
                r.status
            FROM rag.repositories r
            WHERE r.id = :repository_id
            AND (
                r.owner_user_id = :user_id
                OR EXISTS (
                    SELECT 1
                    FROM rag.repository_members rm
                    WHERE rm.repository_id = r.id
                    AND rm.user_id = :user_id
                )
            )
        """),
        {
            "repository_id": payload.repository_id,
            "user_id": payload.user_id,
        },
    ).mappings().one_or_none()

            else:
                repository = db.execute(
        text("""
            SELECT
                r.id,
                r.full_name,
                r.status
            FROM rag.repositories r
            WHERE r.provider = 'github'
            AND lower(r.full_name) = lower(:full_name)
            AND (
                r.owner_user_id = :user_id
                OR EXISTS (
                    SELECT 1
                    FROM rag.repository_members rm
                    WHERE rm.repository_id = r.id
                    AND rm.user_id = :user_id
                )
            )
        """),
        {
            "full_name": payload.full_name.strip(),
            "user_id": payload.user_id,
        },
    ).mappings().one_or_none()

            if repository is None:
                raise HTTPException(
                    status_code=404,
                    detail="Repository not found or access denied.",
                )
            resolved_repository_id = repository["id"]

            if repository["status"] == "deletion_pending":
                raise HTTPException(
                    status_code=409,
                    detail="Repository is pending deletion.",
                )

            # Run embedding, retrieval, overlay resolution,
            # RRF, context building, and prompt construction.
            query_data = prepare_repository_query(
                db=db,
                repository_id=resolved_repository_id,
                user_id=payload.user_id,
                question=question,
            )

        # Phase 2: The database transaction has now committed.
        # Gemini is called outside the database transaction.
        try:
            answer = generate_response(query_data["prompt"])

        except Exception:
            # Do not expose provider errors, API keys, or
            # internal exception details to the client.
            raise HTTPException(
                status_code=502,
                detail="The answer generation service is currently unavailable.",
            )

        # Phase 3: Return answer and source metadata.
        return {
            "status": "success",
            "repository_id": str(resolved_repository_id),
            "repository_name": repository["full_name"],
            "question": question,
            "answer": answer,
            "sources": query_data["sources"],
            "metadata": {
                "included_chunks": query_data["included_chunks"],
                "estimated_context_tokens": query_data["estimated_tokens"],
                "retrieval_counts": query_data["retrieval_counts"],
            },
        }

    except HTTPException:
        raise

    except ValueError as error:
        raise HTTPException(
            status_code=400,
            detail=str(error),
        )

    except Exception:
        import traceback
        traceback.print_exc()

    raise HTTPException(
        status_code=500,
        detail="An internal error occurred while processing the query.",
    )
