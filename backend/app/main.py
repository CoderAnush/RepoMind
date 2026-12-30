import os
import threading
import time
import uvicorn
from contextlib import asynccontextmanager
from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from app.core.config import settings
from app.core.logging import setup_logging, logger
from app.core.database import engine, Base
from app.core import db_state

# Import router modules
from app.api.v1.auth import router as auth_router
from app.api.v1.repositories import router as repo_router
from app.api.v1.chat import router as chat_router
from app.api.v1.documentation import router as doc_router
from app.api.v1.health import router as health_router
from app.api.v1.collaboration import router as collab_router

# Setup structured logging
setup_logging()


def _run_db_startup() -> bool:
    """Apply Alembic migrations then ensure tables exist.

    Never raises: if the database is unreachable (paused Supabase project, bad
    credentials, network blip) this logs the error and returns False so the API
    can still start and report a degraded state instead of crash-looping.
    """
    alembic_ini = os.path.join(os.path.dirname(__file__), "..", "alembic.ini")
    if os.path.exists(alembic_ini):
        try:
            from alembic.config import Config
            from alembic import command

            logger.info("Running database migrations...")
            alembic_cfg = Config(alembic_ini)
            command.upgrade(alembic_cfg, "head")
            logger.info("Database migrations applied successfully.")
        except Exception as e:
            logger.error(f"Error running database migrations at startup: {e}")
            return False

    try:
        logger.info("Initializing relational database tables...")
        Base.metadata.create_all(bind=engine)
        logger.info("Database tables initialized successfully.")
    except Exception as e:
        logger.error(f"Error creating database tables at startup: {e}")
        return False

    return True


db_state.ready = _run_db_startup()


def _ensure_demo_account() -> None:
    """Create demo user + sample repo so demo login is instant."""
    from app.core.database import SessionLocal
    from app.models.user import User
    from app.core.security import get_password_hash
    from app.api.v1.auth import seed_demo_data

    db = SessionLocal()
    try:
        demo = db.query(User).filter(User.email == "demo@repomind.io").first()
        if not demo:
            demo = User(
                id="demo-user-uuid-123456",
                email="demo@repomind.io",
                hashed_password=get_password_hash("demouser123!"),
                full_name="Demo User",
                role="DEVELOPER",
                is_active=True,
            )
            db.add(demo)
            db.commit()
            db.refresh(demo)
            logger.info("[Startup] Demo user created.")
        seed_demo_data(db, demo.id)
    except Exception as e:
        logger.warning(f"[Startup] Demo account seed skipped: {e}")
    finally:
        db.close()


def _retry_db_startup(interval_seconds: int = 30) -> None:
    """Keep trying to reach the database until it comes back, then finish setup."""
    while not db_state.ready:
        time.sleep(interval_seconds)
        if _run_db_startup():
            db_state.ready = True
            logger.info("[Startup] Database is reachable again; setup complete.")
            _ensure_demo_account()


@asynccontextmanager
async def lifespan(app: FastAPI):
    """Startup / shutdown lifecycle hook."""
    if db_state.ready:
        _ensure_demo_account()
    else:
        logger.error("[Startup] Database unavailable; starting in degraded mode and retrying in the background.")
        threading.Thread(target=_retry_db_startup, name="db-startup-retry", daemon=True).start()

    logger.info("[Startup] Validating LLM providers...")
    try:
        from app.services.llm_provider import LLMProviderService
        LLMProviderService.validate_llm_at_startup()
    except Exception as e:
        if settings.APP_ENV == "production":
            logger.error(f"[Startup] LLM validation failed: {e}")
            raise
        logger.warning(f"[Startup] LLM validation skipped in non-production: {e}")

    logger.info("[Startup] Initializing Qdrant connection...")
    try:
        from app.services.vector_db import VectorDBService
        svc = VectorDBService()
        collections = svc.get_collection_names()
        logger.info(f"[Startup] Qdrant ready. Collections: {collections}")
    except Exception as e:
        logger.error(f"[Startup] Qdrant initialization failed: {e}")
    yield


app = FastAPI(
    title=settings.PROJECT_NAME,
    description="RepoMind API: Enterprise Code Intelligence & Documentation Platform",
    version="1.0.0",
    docs_url="/docs",
    redoc_url="/redoc",
    lifespan=lifespan,
)

# CORS setup for frontend interface connection
app.add_middleware(
    CORSMiddleware,
    allow_origins=[
        "http://localhost",
        "http://localhost:80",
        "http://localhost:3000",
        "http://127.0.0.1",
        "http://127.0.0.1:3000",
        "https://repomind-beige.vercel.app"
    ],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

from fastapi.responses import JSONResponse
from fastapi import Request

@app.exception_handler(Exception)
async def global_exception_handler(request: Request, exc: Exception):
    logger.error(f"Unhandled exception in request {request.url}: {exc}", exc_info=True)
    return JSONResponse(
        status_code=500,
        content={"detail": "An internal server error occurred.", "error": str(exc)}
    )


# Register api version 1 routers
app.include_router(auth_router, prefix=f"{settings.API_V1_STR}/auth", tags=["Authentication"])
app.include_router(repo_router, prefix=f"{settings.API_V1_STR}/repositories", tags=["Repositories"])
app.include_router(chat_router, prefix=f"{settings.API_V1_STR}/chat", tags=["RAG Chatbot"])
app.include_router(doc_router, prefix=f"{settings.API_V1_STR}/repositories", tags=["Repository Insights"])
app.include_router(health_router, prefix=f"{settings.API_V1_STR}/health", tags=["Health"])
app.include_router(collab_router, prefix=f"{settings.API_V1_STR}/collab", tags=["Collaboration"])

@app.get("/", tags=["Health"])
def health_check():
    """Service status health check endpoint."""
    return {
        "status": "healthy" if db_state.ready else "degraded",
        "database": "ok" if db_state.ready else "unavailable",
        "project": settings.PROJECT_NAME,
        "api_version": "1.0.0"
    }

if __name__ == "__main__":
    uvicorn.run("main:app", host="0.0.0.0", port=8000, reload=True)
