"""Mardana API — FastAPI application entrypoint.

Phase 1 shell: configuration, structured logging, CORS, security headers,
a /health endpoint, and the v1 routers. Agent runs execute in a separate
worker process (insani_api.workers.runner).
"""

from __future__ import annotations

from contextlib import asynccontextmanager

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from slowapi import _rate_limit_exceeded_handler
from slowapi.errors import RateLimitExceeded
from starlette.middleware.base import BaseHTTPMiddleware
from starlette.responses import JSONResponse

from insani_api.core.config import settings
from insani_api.core.db import engine
from insani_api.core import ops_metrics
from insani_api.core.logging import configure_logging, logger
from insani_api.routers import (
    admin,
    auth,
    entities,
    operations,
    opportunities,
    outreach,
    portals,
    procurement,
    review,
)


class SecurityHeadersMiddleware(BaseHTTPMiddleware):
    async def dispatch(self, request, call_next):
        response = await call_next(request)
        response.headers["X-Content-Type-Options"] = "nosniff"
        response.headers["X-Frame-Options"] = "DENY"
        response.headers["Referrer-Policy"] = "strict-origin-when-cross-origin"
        # API responses carry tokens and business data: never cache them.
        response.headers["Cache-Control"] = "no-store"
        if response.headers.get("content-type", "").startswith("text/html") and not request.url.path.startswith(("/docs", "/redoc")):
            # The only HTML this API serves is the unsubscribe page: no scripts, forms post to self.
            response.headers["Content-Security-Policy"] = "default-src 'none'; style-src 'unsafe-inline'; form-action 'self'; frame-ancestors 'none'"
        ops_metrics.record(request.url.path, response.status_code)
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
    title="Mardana API",
    description="Agentic construction commerce marketplace — operator API",
    version="0.1.0-phase1",
    lifespan=lifespan,
    # Interactive API docs are a development aid; they are not served in production.
    docs_url=None if settings.is_prod else "/docs",
    redoc_url=None if settings.is_prod else "/redoc",
    openapi_url=None if settings.is_prod else "/openapi.json",
)


app.add_middleware(
    CORSMiddleware,
    allow_origins=settings.cors_list(),
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)
app.add_middleware(SecurityHeadersMiddleware)

app.state.limiter = auth.limiter
app.add_exception_handler(RateLimitExceeded, _rate_limit_exceeded_handler)

app.include_router(auth.router)
app.include_router(entities.router)
app.include_router(operations.router)
app.include_router(review.router)
app.include_router(opportunities.router)
app.include_router(outreach.router)
app.include_router(procurement.router)
app.include_router(procurement.public)
app.include_router(admin.router)
app.include_router(portals.router)
app.include_router(portals.public)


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
            "service": "mardana-api",
            "version": "0.1.0-phase1",
            "environment": settings.env,
            "database": db_status,
        }
    )


@app.get("/")
async def root() -> dict[str, str]:
    return {
        "service": "mardana-api",
        "docs": "/docs",
        "health": "/health",
    }
