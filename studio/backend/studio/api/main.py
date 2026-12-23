"""The Rattle Studio API. It stores projects and queues builds; it never runs user code."""

import logging
from contextlib import asynccontextmanager

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from starlette.exceptions import HTTPException as StarletteHTTPException

from ..common import queue
from ..common.config import get_settings
from ..common.db import init_db
from .routers import admin, auth, builds, projects, system

log = logging.getLogger("studio.api")


def create_app() -> FastAPI:
    settings = get_settings()

    @asynccontextmanager
    async def lifespan(_app: FastAPI):
        init_db()
        try:
            queue.ensure_group()
        except Exception as error:  # The API still serves projects if Redis is briefly down.
            log.warning("could not reach Redis at startup: %s", error)
        if settings.registration_mode == "open":
            log.warning("Registration is open to anyone. Upstream Rattle says it is not security audited and "
                        "should not verify untrusted code; keep workers in microVMs (see docs/SECURITY.md).")
        yield

    app = FastAPI(
        lifespan=lifespan,
        title="Rattle Studio API",
        version="0.1.0",
        description="Projects, builds and live build events for Rattle Studio. These are Studio's own endpoints, "
                    "not upstream Rattle APIs.",
        docs_url="/api/reference",
        redoc_url=None,
        openapi_url="/api/openapi.json",
    )

    @app.middleware("http")
    async def security_headers(request: Request, call_next):
        response = await call_next(request)
        response.headers.setdefault("X-Content-Type-Options", "nosniff")
        response.headers.setdefault("Referrer-Policy", "same-origin")
        response.headers.setdefault("X-Frame-Options", "DENY")
        if request.url.path.startswith("/api/") and not request.url.path.endswith("/events"):
            response.headers.setdefault("Cache-Control", "no-store")
        return response

    @app.exception_handler(StarletteHTTPException)
    async def http_error(request: Request, error: StarletteHTTPException):
        return JSONResponse({"error": error.detail}, status_code=error.status_code, headers=error.headers)

    @app.exception_handler(RequestValidationError)
    async def validation_error(request: Request, error: RequestValidationError):
        messages = []
        for item in error.errors()[:5]:
            field = ".".join(str(part) for part in item.get("loc", [])[1:])
            messages.append(f"{field}: {item.get('msg')}" if field else item.get("msg", "invalid request"))
        return JSONResponse({"error": "; ".join(messages) or "invalid request"}, status_code=422)

    for module in (auth, projects, builds, system, admin):
        app.include_router(module.router)
    return app


app = create_app()
