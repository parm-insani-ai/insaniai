"""Insani API — FastAPI application entrypoint.

Phase 1 shell: configuration, structured logging, CORS, security headers,
a /health endpoint, and a stub for routers. Auth, agent routes, approval
routes, and durable job wiring come in the next commit.
"""

from __future__ import annotations

from contextlib import asynccontextmanager

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from starlette.middleware.base import BaseHTTPMiddleware
from starlette.responses import JSONResponse

from insani_api.core.config import settings
from insani_api.core.db import engine
from insani_api.core.logging import configure_logging, logger


class SecurityHeadersMiddleware(BaseHTTPMiddleware):
    async def dispatch(self, request, call_next):
        response = await call_next(request)
        response.headers["X-Content-Type-Options"] = "nosniff"
        response.headers["X-Frame-Options"] = "DENY"
        response.headers["Referrer-Policy"] = "strict-origin-when-cross-origin"
        if settings.is_prod:
            response.headers["Strict-Transport-Security"] = (
                "max-age=63072000; includeSubDomains; preload"
            )
        return response


@asynccontextmanager
async def lifespan(_: FastAPI):
    configure_logging()
    logger.info("insani.api.startup", env=settings.env)
    yield
    await engine.dispose()
    logger.info("insani.api.shutdown")


app = FastAPI(
    title="Insani API",
    description="Agentic construction commerce marketplace — operator API",
    version="0.1.0-phase1",
    lifespan=lifespan,
    docs_url="/docs",
    redoc_url="/redoc",
)


app.add_middleware(
    CORSMiddleware,
    allow_origins=settings.cors_list(),
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)
app.add_middleware(SecurityHeadersMiddleware)


@app.get("/health")
async def health() -> JSONResponse:
    from sqlalchemy import text

    db_status = "unknown"
    try:
        async with engine.connect() as conn:
            await conn.execute(text("SELECT 1"))
        db_status = "connected"
    except Exception as exc:  # pragma: no cover
        db_status = f"unreachable: {type(exc).__name__}"

    return JSONResponse(
        {
            "status": "healthy" if db_status == "connected" else "degraded",
            "service": "insani-api",
            "version": "0.1.0-phase1",
            "environment": settings.env,
            "database": db_status,
        }
    )


@app.get("/")
async def root() -> dict[str, str]:
    return {
        "service": "insani-api",
        "docs": "/docs",
        "health": "/health",
    }
