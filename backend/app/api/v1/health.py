"""
Health check endpoints for infrastructure components.

GET /api/v1/health/ping   — Simple API reachability check.
GET /api/v1/health/qdrant — Qdrant connectivity, collection list, and smoke-test.
GET /api/v1/health/diagnostics — DB/repo diagnostics (JWT required in production).
"""
from typing import Optional

from fastapi import APIRouter, Depends, HTTPException, status
from fastapi.security import OAuth2PasswordBearer
from sqlalchemy.orm import Session

from app.core import db_state
from app.core.config import settings
from app.core.logging import logger
from app.core.database import get_db
from app.core.security import decode_access_token
from app.models.user import User

router = APIRouter()

_oauth2_optional = OAuth2PasswordBearer(
    tokenUrl=f"{settings.API_V1_STR}/auth/token",
    auto_error=False,
)


def _diagnostics_auth(
    db: Session = Depends(get_db),
    token: Optional[str] = Depends(_oauth2_optional),
) -> Optional[User]:
    if settings.APP_ENV != "production":
        return None
    if not token:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Could not validate credentials",
            headers={"WWW-Authenticate": "Bearer"},
        )
    user_id = decode_access_token(token)
    if user_id is None:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Could not validate credentials",
            headers={"WWW-Authenticate": "Bearer"},
        )
    user = db.query(User).filter(User.id == user_id).first()
    if user is None:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Could not validate credentials",
            headers={"WWW-Authenticate": "Bearer"},
        )
    return user


@router.get("/ping", tags=["Health"])
def ping():
    """Lightweight liveness probe for frontend API discovery."""
    return {
        "status": "ok",
        "service": settings.PROJECT_NAME,
        "database": "ok" if db_state.ready else "unavailable",
    }


@router.get("/qdrant", tags=["Health"])
def qdrant_health():
    """
    Checks connectivity to Qdrant, verifies production collections, and payload indexes.
    """
    from app.services.vector_db import VectorDBService

    try:
        svc = VectorDBService()

        collections_info = svc.client.get_collections().collections
        collection_names = [c.name for c in collections_info]

        required_collections = [settings.QDRANT_COLLECTION_CODE, settings.QDRANT_COLLECTION_DOCS]
        collections_exist = all(col in collection_names for col in required_collections)

        payload_indexes = []
        is_local_in_memory = "Local" in type(svc.client._client).__name__
        for col in required_collections:
            if col in collection_names:
                try:
                    col_info = svc.client.get_collection(collection_name=col)
                    schema = col_info.payload_schema or {}
                    if "repository_id" in schema or is_local_in_memory:
                        payload_indexes.append(f"{col}:repository_id")
                except Exception:
                    pass

        indexes_exist = len(payload_indexes) == len(required_collections)

        health_status = "healthy"
        if not collections_exist or not indexes_exist:
            health_status = "degraded"

        in_memory = svc.is_in_memory()
        result = {
            "status": health_status,
            "mode": "in_memory_fallback" if in_memory else "remote",
            "collections": collection_names,
            "payload_indexes": payload_indexes
        }
        if in_memory:
            # The configured Qdrant server was unreachable at startup, so vectors live in
            # process memory and are lost on every restart. Do not report this as healthy.
            result["status"] = "degraded"
            result["warning"] = (
                "Qdrant is unreachable; using an in-memory fallback. "
                "Indexed data will not persist across restarts."
            )
        return result
    except Exception as e:
        logger.error(f"[Qdrant Health] Check failed: {e}")
        return {
            "status": "error",
            "collections": [],
            "payload_indexes": []
        }


@router.get("/diagnostics", tags=["Health"])
def diagnostics(
    db: Session = Depends(get_db),
    _current_user: Optional[User] = Depends(_diagnostics_auth),
):
    """
    Diagnostics endpoint to inspect database rows, job progress, and config keys.
    Requires JWT when APP_ENV=production.
    """
    from sqlalchemy import func
    from app.models.document import CodeChunk, GeneratedDocumentation
    from app.models.repository import Repository
    from app.models.job import ProcessingJob

    chunk_counts = dict(
        db.query(CodeChunk.repository_id, func.count(CodeChunk.id))
        .group_by(CodeChunk.repository_id)
        .all()
    )
    doc_counts = dict(
        db.query(GeneratedDocumentation.repository_id, func.count(GeneratedDocumentation.id))
        .group_by(GeneratedDocumentation.repository_id)
        .all()
    )

    repos = db.query(Repository).order_by(Repository.created_at.desc()).limit(50).all()
    repo_stats = []
    for r in repos:
        jobs = db.query(ProcessingJob).filter(ProcessingJob.repository_id == r.id).all()
        job_info = [{"step": j.step, "status": j.status, "error": j.error_message} for j in jobs]
        repo_stats.append({
            "id": r.id,
            "name": r.name,
            "status": r.status,
            "chunks": chunk_counts.get(r.id, 0),
            "docs": doc_counts.get(r.id, 0),
            "jobs": job_info,
        })

    qdrant_url = settings.QDRANT_URL
    qdrant_key = settings.QDRANT_API_KEY[:10] + "..." if settings.QDRANT_API_KEY else None

    return {
        "qdrant_url": qdrant_url,
        "qdrant_key_prefix": qdrant_key,
        "repositories": repo_stats
    }
