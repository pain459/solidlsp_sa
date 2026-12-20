# SPDX-License-Identifier: LicenseRef-MITNC-1.0

"""Warm session pool: bounded, single-flight activation, idle-TTL eviction.

solidlsp's ``SolidLanguageServer`` is a synchronous, blocking stdio client. Every
operation therefore runs in a worker thread (bounded executor) while a per-session
lock serializes LSP requests. The manager implements the langserv worker-platform
principles:

- sessions are keyed by ``(workspace, language)`` and reused across requests;
- concurrent activations for the same key are single-flighted (one process spawn,
  all waiters share the result);
- the number of live language servers is bounded by ``max_sessions`` - exceeding
  the cap raises ``SessionLimitExceededError`` (explicit, never silent);
- a reaper loop evicts sessions idle longer than ``session_idle_ttl_s``.
"""

import asyncio
import hashlib
import logging
import threading
import time
import uuid
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, field
from typing import Any

from solidlsp import SolidLanguageServer
from solidlsp.ls_config import LanguageServerConfig, LanguageServerId
from solidlsp.settings import SolidLSPSettings

from .config import ServerConfig
from .errors import InvalidRequestError, SessionLimitExceededError, SessionNotFoundError
from .metrics import QUERY_DURATION, SESSIONS_ACTIVE, SESSIONS_TOTAL

log = logging.getLogger(__name__)


@dataclass
class Session:
    """A warm ``(workspace, language)`` language-server session."""

    session_id: str
    workspace: str
    language: str
    ls_id: LanguageServerId
    ls: SolidLanguageServer
    created_at: float
    last_used: float
    lock: threading.Lock = field(default_factory=threading.Lock)

    def info(self) -> dict[str, Any]:
        return {
            "session_id": self.session_id,
            "workspace": self.workspace,
            "language": self.language,
            "created_at": self.created_at,
            "last_used": self.last_used,
            "idle_for_s": round(max(0.0, time.time() - self.last_used), 3),
        }


class SessionManager:
    """Manages the warm pool of language-server sessions."""

    def __init__(self, config: ServerConfig):
        self._config = config
        self._sessions: dict[str, Session] = {}
        self._by_key: dict[tuple[str, str], str] = {}
        self._activation_locks: dict[tuple[str, str], asyncio.Lock] = {}
        self._executor = ThreadPoolExecutor(
            max_workers=max(4, config.max_sessions), thread_name_prefix="solidlsp-op"
        )
        self._started_at = time.time()

    # ------------------------------------------------------------------ activate

    async def activate(self, workspace: str, language: str) -> Session:
        """Return the warm session for ``(workspace, language)``, starting it if needed."""
        key = (workspace, language)
        existing_id = self._by_key.get(key)
        if existing_id is not None:
            session = self._sessions[existing_id]
            self._touch(session)
            return session

        if len(self._sessions) >= self._config.max_sessions:
            raise SessionLimitExceededError(
                f"session limit reached ({self._config.max_sessions}); "
                "stop an idle session or raise SOLIDLSPLS_MAX_SESSIONS",
                {"active_sessions": len(self._sessions), "max_sessions": self._config.max_sessions},
            )

        lock = self._activation_locks.setdefault(key, asyncio.Lock())
        async with lock:  # single-flight: concurrent activations of one key share the spawn
            existing_id = self._by_key.get(key)
            if existing_id is not None:  # another activation completed while we waited
                session = self._sessions[existing_id]
                self._touch(session)
                return session
            session = await self._create_session(workspace, language)
            self._sessions[session.session_id] = session
            self._by_key[key] = session.session_id
            SESSIONS_TOTAL.labels(action="activated").inc()
            SESSIONS_ACTIVE.inc()
            log.info("Activated session %s (%s @ %s)", session.session_id, language, workspace)
            return session

    async def _create_session(self, workspace: str, language: str) -> Session:
        try:
            ls_id = LanguageServerId(language)
        except ValueError:
            raise InvalidRequestError(
                f"unsupported language '{language}'; use a LanguageServerId key (e.g. 'msl', 'python')",
                {"language": language},
            )
        ls_config = LanguageServerConfig(
            ls_id=ls_id,
            ignored_paths=[],
            trace_lsp_communication=False,
            workspace_folders=["."],
            additional_workspace_folders=[],
        )
        # solidlsp stores symbol caches under project_data_path; keep them in a
        # server-managed writable directory (keyed by workspace+language) so
        # read-only workspace mounts work and caches survive across sessions.
        project_key = hashlib.sha256(f"{workspace}|{language}".encode()).hexdigest()[:16]
        settings = SolidLSPSettings(
            solidlsp_dir=str(self._config.resolved_data_dir / "solidlsp"),
            project_data_path=str(self._config.resolved_data_dir / "projects" / project_key),
        )
        ls = SolidLanguageServer.create(ls_config, workspace, solidlsp_settings=settings)

        def _start() -> None:
            ls.start()

        await asyncio.to_thread(_start)
        session = Session(
            session_id=uuid.uuid4().hex[:12],
            workspace=workspace,
            language=language,
            ls_id=ls_id,
            ls=ls,
            created_at=time.time(),
            last_used=time.time(),
        )
        return session

    # ------------------------------------------------------------------- queries

    async def get(self, session_id: str) -> Session:
        session = self._sessions.get(session_id)
        if session is None:
            raise SessionNotFoundError(f"unknown session '{session_id}'", {"session_id": session_id})
        return session

    async def query(self, session_id: str, operation: str, fn: Callable[[SolidLanguageServer], Any]) -> Any:
        """Run ``fn(ls)`` against the session in a worker thread, serialized per session."""
        session = await self.get(session_id)

        def _run() -> Any:
            with session.lock:
                session.last_used = time.time()
                return fn(session.ls)

        with QUERY_DURATION.labels(operation=operation).time():
            return await asyncio.to_thread(_run)

    # ---------------------------------------------------------------- lifecycle

    async def list(self) -> list[dict[str, Any]]:
        return [session.info() for session in self._sessions.values()]

    async def stop(self, session_id: str) -> None:
        session = await self.get(session_id)
        await self._close(session)

    async def _close(self, session: Session) -> None:
        self._sessions.pop(session.session_id, None)
        self._by_key.pop((session.workspace, session.language), None)
        SESSIONS_TOTAL.labels(action="stopped").inc()
        SESSIONS_ACTIVE.dec()

        def _stop() -> None:
            with session.lock:
                session.ls.stop()  # never raises; logs shutdown problems

        await asyncio.to_thread(_stop)
        log.info("Stopped session %s (%s @ %s)", session.session_id, session.language, session.workspace)

    async def shutdown(self) -> None:
        for session in list(self._sessions.values()):
            await self._close(session)
        self._executor.shutdown(wait=False, cancel_futures=True)

    # -------------------------------------------------------------------- reaper

    async def reap_idle(self) -> int:
        """Stop every session idle longer than the configured TTL; return the count stopped."""
        now = time.time()
        idle = [s for s in self._sessions.values() if now - s.last_used > self._config.session_idle_ttl_s]
        for session in idle:
            await self._close(session)
        if idle:
            log.info("Reaper evicted %d idle session(s)", len(idle))
        return len(idle)

    async def reaper_loop(self) -> None:
        while True:
            await asyncio.sleep(self._config.reaper_interval_s)
            try:
                await self.reap_idle()
            except Exception:  # pragma: no cover - reaper must never die silently
                log.exception("Idle-session reaper iteration failed")

    # -------------------------------------------------------------------- status

    def active_count(self) -> int:
        return len(self._sessions)

    @property
    def started_at(self) -> float:
        return self._started_at

    def _touch(self, session: Session) -> None:
        session.last_used = time.time()