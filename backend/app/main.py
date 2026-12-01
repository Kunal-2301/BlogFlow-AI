from __future__ import annotations

from contextlib import asynccontextmanager

from fastapi import FastAPI
from fastapi.exceptions import RequestValidationError
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse
from starlette.requests import Request

from app.api.v1.publishing import public as publishing_public
from app.api.v1.router import api_router
from app.core.config import get_settings
from app.core.errors import install_error_handlers
from app.core.logging import configure_logging
from app.database.session import get_engine


@asynccontextmanager
async def lifespan(_: FastAPI):
    import asyncio
    import logging
    import os

    configure_logging()
    get_engine()
    s = get_settings()
    if s.langsmith_tracing:
        if os.environ.get("LANGSMITH_API_KEY") or os.environ.get("LANGCHAIN_API_KEY"):
            os.environ["LANGSMITH_TRACING"] = "true"
            os.environ.setdefault("LANGSMITH_PROJECT", "blogflow-ai")
        else:
            logging.getLogger(__name__).warning("BLOGFLOW_LANGSMITH_TRACING is on but LANGSMITH_API_KEY is not set; tracing disabled")
    stop, task = asyncio.Event(), None
    if s.embedded_worker:
        from app.worker import worker_loop
        task = asyncio.create_task(worker_loop(stop))
    yield
    stop.set()
    if task:
        await task
    await get_engine().dispose()


def create_app() -> FastAPI:
    s = get_settings()
    app = FastAPI(title="BlogFlow AI", version="0.1.0", lifespan=lifespan,
                  description="Research smarter. Write better. Publish confidently.")
    app.add_middleware(CORSMiddleware, allow_origins=s.cors_origins, allow_credentials=True,
                       allow_methods=["*"], allow_headers=["*"])
    install_error_handlers(app)

    @app.middleware("http")
    async def _security_headers(request: Request, call_next):
        resp = await call_next(request)
        resp.headers.setdefault("X-Content-Type-Options", "nosniff")
        resp.headers.setdefault("Referrer-Policy", "no-referrer")
        resp.headers.setdefault("X-Frame-Options", "DENY")
        return resp

    @app.exception_handler(RequestValidationError)
    async def _validation(_: Request, exc: RequestValidationError):
        return JSONResponse({"error": {"code": "validation_error", "message": "Invalid request",
                                       "details": [{"loc": e["loc"], "msg": e["msg"]} for e in exc.errors()]}},
                            status_code=422)

    @app.get("/health", tags=["meta"])
    async def health():
        return {"status": "ok"}

    app.include_router(api_router)
    app.include_router(publishing_public)
    return app


app = create_app()
