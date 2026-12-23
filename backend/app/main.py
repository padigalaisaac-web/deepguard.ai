from contextlib import asynccontextmanager

from fastapi import FastAPI, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse

from app.core.config import settings
from app.core.rate_limit import SecurityAndRateLimitMiddleware
from app.database.session import init_db
from app.api import api_router


@asynccontextmanager
async def lifespan(app: FastAPI):
    print("Starting DeepGuard backend...")

    try:
        init_db()
        print("Database initialized successfully.")
    except Exception as exc:
        print(f"Database initialization failed: {exc}")

    try:
        from app.ai.detectors.real_ai_detector import get_session
        get_session()
        print("ONNX AI Model loaded and warmed up into memory.")
    except Exception as exc:
        print(f"ONNX Model pre-load warning (will load on first request): {exc}")

    yield

    print("DeepGuard backend stopped.")


app = FastAPI(
    title=settings.APP_TITLE,
    description=(
        "Enterprise-grade AI deepfake detection "
        "web service for images, videos, and audio."
    ),
    version="1.0.0",
    lifespan=lifespan,
)

app.add_middleware(
    CORSMiddleware,
    allow_origins=settings.effective_cors_origins,
    allow_credentials=True,
    allow_methods=["GET", "POST", "PUT", "PATCH", "DELETE", "OPTIONS"],
    allow_headers=["Authorization", "Content-Type", "Accept"],
)

app.add_middleware(SecurityAndRateLimitMiddleware)

app.include_router(
    api_router,
    prefix=settings.API_V1_STR,
)


@app.get("/")
def root():
    return {
        "app": settings.PROJECT_NAME,
        "title": settings.APP_TITLE,
        "tagline": "Detect. Verify. Trust.",
        "version": "1.0.0",
        "status": "online",
        "docs_url": "/docs",
    }


@app.get("/health")
def health_check():
    return {
        "status": "ok",
        "mode": (
            "prototype"
            if settings.DEMO_MODE
            else "production"
        ),
    }


@app.exception_handler(Exception)
async def global_exception_handler(
    request: Request,
    exc: Exception,
):
    print(f"Unhandled server error: {exc}")

    return JSONResponse(
        status_code=500,
        content={
            "detail": (
                "Internal server error. "
                "Check Render logs."
            )
        },
    )
