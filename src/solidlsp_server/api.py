# SPDX-License-Identifier: LicenseRef-MITNC-1.0

"""REST API surface: FastAPI app with auth, metrics, health, and session endpoints."""

import asyncio
import hmac
import logging
import os
import time
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from pathlib import Path

import uvicorn
from fastapi import Depends, FastAPI, Query, Request
from fastapi.responses import JSONResponse, Response

from .config import ServerConfig
from .errors import (
    AuthenticationError,
    InvalidRequestError,
    SessionNotFoundError,
    SolidlspServerException,
    WorkspaceNotAllowedError,
)
from .metrics import HTTP_REQUESTS, QUERY_DURATION
from .models import CreateSessionRequest, FileQuery, PositionQuery, SessionInfo, WarmRequest
from .serialize import to_jsonable
from .sessions import SessionManager, workspace_within_roots
from .version import __version__

log = logging.getLogger(__name__)

# Endpoints exempt from API-key auth (health/metrics stay scrapeable).
_AUTH_EXEMPT_PATHS = {"/health", "/metrics"}


def create_app(config: ServerConfig | None = None) -> FastAPI:
    config = config or ServerConfig.from_env()
    manager = SessionManager(config)

    if not config.api_key:
        log.warning("SOLIDLSPLS_API_KEY is not set - the API is UNAUTHENTICATED (development mode)")
    else:
        log.info("API-key authentication enabled")
    if not config.allowed_workspaces:
        log.warning("SOLIDLSPLS_ALLOWED_WORKSPACES is not set - any workspace path is accepted")

    @asynccontextmanager
    async def lifespan(app: FastAPI) -> AsyncIterator[None]:
        reaper_task = None
        warm_task = None
        if config.reaper_interval_s > 0:
            reaper_task = asyncio.create_task(manager.reaper_loop())
        if manager.warm_targets():
            # warm pre-allocation runs in the background so the port opens
            # immediately; /status reports progress
            warm_task = asyncio.create_task(manager.warm_all())
            warm_task.add_done_callback(
                lambda t: log.exception("Warm pre-allocation failed", exc_info=t.exception()) if not t.cancelled() and t.exception() else None
            )
        try:
            yield
        finally:
            for task in (warm_task, reaper_task):
                if task is not None:
                    task.cancel()
                    try:
                        await task
                    except asyncio.CancelledError:
                        pass
            await manager.shutdown()

    app = FastAPI(
        title="solidlsp server",
        description="Containerizable, scalable web service wrapping the solidlsp LSP framework",
        version=__version__,
        lifespan=lifespan,
    )

    # ------------------------------------------------------------------ auth

    async def require_api_key(request: Request) -> None:
        if request.url.path in _AUTH_EXEMPT_PATHS or not config.api_key:
            return
        token = ""
        auth_header = request.headers.get("authorization", "")
        if auth_header.lower().startswith("bearer "):
            token = auth_header[7:].strip()
        else:
            token = request.headers.get("x-api-key", "").strip()
        if not token or not hmac.compare_digest(token, config.api_key):
            raise AuthenticationError("missing or invalid API key (Authorization: Bearer <key> or X-API-Key)")

    # --------------------------------------------------------------- metrics

    @app.middleware("http")
    async def metrics_middleware(request: Request, call_next):
        response = await call_next(request)
        route = request.scope.get("route")
        route_template = getattr(route, "path", "unmatched")
        HTTP_REQUESTS.labels(
            method=request.method,
            route=route_template,
            status=response.status_code // 100,
        ).inc()
        return response

    # -------------------------------------------------------------- errors

    @app.exception_handler(SolidlspServerException)
    async def solidlsp_error_handler(request: Request, exc: SolidlspServerException) -> JSONResponse:
        return JSONResponse(
            status_code=exc.status_code,
            content={"error": exc.error_name, "message": exc.message, "details": exc.details},
        )

    @app.exception_handler(Exception)
    async def unhandled_error_handler(request: Request, exc: Exception) -> JSONResponse:
        log.exception("Unhandled error on %s %s", request.method, request.url.path)
        return JSONResponse(
            status_code=500,
            content={"error": "internal_error", "message": "internal server error", "details": {}},
        )

    # ------------------------------------------------------------- helpers

    def validate_workspace(workspace: str) -> str:
        if not os.path.isabs(workspace):
            raise InvalidRequestError("workspace must be an absolute path", {"workspace": workspace})
        path = Path(workspace)
        if not path.is_dir():
            raise InvalidRequestError(f"workspace is not an existing directory: {workspace}", {"workspace": workspace})
        resolved = str(path.resolve())
        if not workspace_within_roots(resolved, config.allowed_workspaces):
            raise WorkspaceNotAllowedError(
                f"workspace '{workspace}' is outside the allowed roots",
                {"workspace": workspace, "allowed_workspaces": list(config.allowed_workspaces)},
            )
        return resolved

    # -------------------------------------------------------------- routes

    @app.get("/health")
    async def health() -> dict:
        return {"status": "ok"}

    @app.get("/ready")
    async def ready(_=Depends(require_api_key)) -> dict:
        return {
            "status": "ready",
            "sessions_active": manager.active_count(),
            "max_sessions": manager.max_sessions,
        }

    @app.get("/status")
    async def status(_=Depends(require_api_key)) -> dict:
        return {
            "version": __version__,
            "uptime_s": round(time.time() - manager.started_at, 1),
            "sessions_active": manager.active_count(),
            "capacity": manager.cap_info(),
            **manager.warm_progress(),
            "session_idle_ttl_s": config.session_idle_ttl_s,
            "allowed_workspaces": list(config.allowed_workspaces),
            "auth_enabled": bool(config.api_key),
        }

    @app.get("/metrics")
    async def metrics() -> Response:
        from prometheus_client import CONTENT_TYPE_LATEST, generate_latest

        return Response(content=generate_latest(), media_type=CONTENT_TYPE_LATEST)

    @app.post("/sessions", response_model=SessionInfo)
    async def create_session(body: CreateSessionRequest, _=Depends(require_api_key)) -> dict:
        workspace = validate_workspace(body.workspace)
        with QUERY_DURATION.labels(operation="session_create").time():
            session = await manager.activate(workspace, body.language)
        return session.info()

    @app.post("/warm")
    async def warm(body: WarmRequest, _=Depends(require_api_key)) -> dict:
        """Batch warm pre-allocation: activate every item that fits under the cap;
        per-item results (cap/limit failures are explicit, batch never aborts)."""
        results = []
        activated = 0
        for item in body.items:
            try:
                workspace = validate_workspace(item.workspace)
                with QUERY_DURATION.labels(operation="session_create").time():
                    session = await manager.activate(workspace, item.language)
                results.append({"workspace": item.workspace, "language": item.language, "status": "ok", "session_id": session.session_id})
                activated += 1
            except SolidlspServerException as e:
                results.append({"workspace": item.workspace, "language": item.language, "status": "error", "error": e.error_name, "message": e.message})
        return {"total": len(body.items), "activated": activated, "max_sessions": manager.max_sessions, "results": results}

    @app.get("/sessions")
    async def list_sessions(_=Depends(require_api_key)) -> list[dict]:
        return await manager.list()

    @app.get("/sessions/{session_id}")
    async def get_session(session_id: str, _=Depends(require_api_key)) -> dict:
        session = await manager.get(session_id)
        return session.info()

    @app.delete("/sessions/{session_id}")
    async def delete_session(session_id: str, _=Depends(require_api_key)) -> dict:
        await manager.get(session_id)  # 404 if unknown
        with QUERY_DURATION.labels(operation="session_stop").time():
            await manager.stop(session_id)
        return {"stopped": True, "session_id": session_id}

    @app.post("/sessions/{session_id}/symbols/document")
    async def document_symbols(session_id: str, body: FileQuery, _=Depends(require_api_key)) -> list:
        def run(ls):
            return ls.request_document_overview(body.file_path)

        result = await manager.query(session_id, "symbols_document", run)
        return [to_jsonable(s) for s in result]

    @app.post("/sessions/{session_id}/symbols/tree")
    async def symbol_tree(session_id: str, _=Depends(require_api_key)) -> list:
        def run(ls):
            return ls.request_full_symbol_tree()

        result = await manager.query(session_id, "symbols_tree", run)
        return [to_jsonable(s) for s in result]

    @app.post("/sessions/{session_id}/definition")
    async def definition(session_id: str, body: PositionQuery, _=Depends(require_api_key)) -> list:
        def run(ls):
            return ls.request_definition(body.file_path, body.line, body.column)

        result = await manager.query(session_id, "definition", run)
        return [to_jsonable(loc) for loc in result]

    @app.post("/sessions/{session_id}/references")
    async def references(session_id: str, body: PositionQuery, _=Depends(require_api_key)) -> list:
        def run(ls):
            return ls.request_references(body.file_path, body.line, body.column)

        result = await manager.query(session_id, "references", run)
        return [to_jsonable(loc) for loc in result]

    @app.post("/sessions/{session_id}/hover")
    async def hover(session_id: str, body: PositionQuery, _=Depends(require_api_key)):
        def run(ls):
            return ls.request_hover(body.file_path, body.line, body.column)

        result = await manager.query(session_id, "hover", run)
        return to_jsonable(result)

    @app.get("/sessions/{session_id}/file")
    async def read_file(session_id: str, path: str = Query(min_length=1), _=Depends(require_api_key)) -> dict:
        def run(ls):
            return ls.retrieve_full_file_content(path)

        content = await manager.query(session_id, "file", run)
        return {"file_path": path, "content": content}

    return app


def run_server() -> None:
    """Console-script entrypoint: ``python -m solidlsp_server``."""
    logging.basicConfig(
        level=os.environ.get("SOLIDLSPLS_LOG_LEVEL", "INFO"),
        format="%(asctime)s %(levelname)s %(name)s: %(message)s",
    )
    config = ServerConfig.from_env()
    app = create_app(config)
    log.info("solidlsp server listening on %s:%s", config.host, config.port)
    uvicorn.run(app, host=config.host, port=config.port, log_level=os.environ.get("SOLIDLSPLS_LOG_LEVEL", "info").lower())


if __name__ == "__main__":
    run_server()