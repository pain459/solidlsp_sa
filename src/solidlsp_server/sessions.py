# SPDX-License-Identifier: LicenseRef-MITNC-1.0

"""Warm session pool: bounded, single-flight activation, idle-TTL eviction,
memory-adaptive capacity, and warm pre-allocation.

solidlsp's ``SolidLanguageServer`` is a synchronous, blocking stdio client. Every
operation therefore runs in a worker thread (bounded executor) while a per-session
lock serializes LSP requests. The manager implements the langserv worker-platform
principles:

- sessions are keyed by ``(workspace, language)`` and reused across requests;
- concurrent activations for the same key are single-flighted (one process spawn,
  all waiters share the result);
- the number of live language servers is bounded - either explicitly
  (``SOLIDLSPLS_MAX_SESSIONS``) or derived from the container's available memory
  (cgroup limit / session footprint); exceeding the cap raises
  ``SessionLimitExceededError`` (explicit, never silent);
- a reaper loop evicts sessions idle longer than ``session_idle_ttl_s``;
- ``warm_all`` pre-allocates sessions for a set of workspaces at startup (the
  "launch a container with 50 repos -> 50 LSP processes" deployment shape).
"""

# NOTE: lazy annotations - the SessionManager.list method shadows the builtin
# inside the class body, which would break later annotations like list[tuple[...]]
from __future__ import annotations

import asyncio
import hashlib
import logging
import os
import threading
import time
import uuid
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from solidlsp import SolidLanguageServer
from solidlsp.ls_config import LanguageServerConfig, LanguageServerId
from solidlsp.settings import SolidLSPSettings

from .config import ServerConfig
from .errors import InvalidRequestError, SessionLimitExceededError, SessionNotFoundError, SolidlspServerException
from .memory import MemoryInfo, child_rss_bytes, compute_max_sessions, detect_memory_limit
from .metrics import QUERY_DURATION, SESSIONS_ACTIVE, SESSION_MEMORY_BYTES, SESSIONS_TOTAL

log = logging.getLogger(__name__)

# conservative fallback when memory detection fails (should not happen on Linux)
_FALLBACK_MAX_SESSIONS = 16


def workspace_within_roots(resolved_workspace: str, allowed_workspaces: tuple[str, ...]) -> bool:
    """True when ``resolved_workspace`` is one of the allowed roots or under one."""
    if not allowed_workspaces:
        return True
    roots = [str(Path(root).resolve()) for root in allowed_workspaces]
    return any(resolved_workspace == root or resolved_workspace.startswith(root + os.sep) for root in roots)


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
        self._memory, self._cap_mode = self._resolve_capacity(config)
        self._max_sessions = config.max_sessions if config.max_sessions is not None else self._compute_cap(config)
        self._executor = ThreadPoolExecutor(
            max_workers=max(4, self._max_sessions), thread_name_prefix="solidlsp-op"
        )
        self._started_at = time.time()
        # warm pre-allocation state
        self._warm_total = 0
        self._warm_done = 0

    # ------------------------------------------------------------------ capacity

    def _resolve_capacity(self, config: ServerConfig) -> tuple[MemoryInfo | None, str]:
        """Detect the governing memory limit; mode is 'explicit', 'auto' or 'fallback'."""
        if config.max_sessions is not None:
            return None, "explicit"
        try:
            return detect_memory_limit(), "auto"
        except RuntimeError as e:
            log.warning("memory detection failed (%s); falling back to %d sessions", e, _FALLBACK_MAX_SESSIONS)
            return None, "fallback"

    def _compute_cap(self, config: ServerConfig) -> int:
        if self._memory is None:  # fallback mode
            return _FALLBACK_MAX_SESSIONS
        cap = compute_max_sessions(
            self._memory, config.session_footprint_bytes, config.memory_budget_ratio, config.memory_overhead_bytes
        )
        log.info(
            "memory-adaptive capacity: limit=%d MiB (%s), footprint=%.0f MiB, ratio=%.2f -> %d sessions",
            self._memory.limit_bytes // (1024 * 1024),
            self._memory.source,
            config.session_footprint_mb,
            config.memory_budget_ratio,
            cap,
        )
        return cap

    def cap_info(self) -> dict[str, Any]:
        """Capacity block for /status (memory limit, footprint, effective cap, live RSS)."""
        info: dict[str, Any] = {
            "cap_mode": self._cap_mode,
            "max_sessions": self._max_sessions,
            "session_footprint_bytes": int(self._config.session_footprint_bytes),
            "memory_budget_ratio": self._config.memory_budget_ratio,
            "memory_overhead_bytes": int(self._config.memory_overhead_bytes),
            "child_rss_bytes": child_rss_bytes(),
        }
        if self._memory is not None:
            info["memory_limit_bytes"] = self._memory.limit_bytes
            info["memory_limit_source"] = self._memory.source
        return info

    # ------------------------------------------------------------------ activate

    async def activate(self, workspace: str, language: str) -> Session:
        """Return the warm session for ``(workspace, language)``, starting it if needed."""
        key = (workspace, language)
        existing_id = self._by_key.get(key)
        if existing_id is not None:
            session = self._sessions[existing_id]
            self._touch(session)
            return session

        if len(self._sessions) >= self._max_sessions:
            raise SessionLimitExceededError(
                f"session limit reached ({self._max_sessions}, {self._cap_mode} capacity); "
                "stop an idle session, lower SOLIDLSPLS_SESSION_FOOTPRINT_MB, or raise SOLIDLSPLS_MAX_SESSIONS",
                {"active_sessions": len(self._sessions), "max_sessions": self._max_sessions, "cap_mode": self._cap_mode},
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

    # --------------------------------------------------------------------- warm

    def warm_targets(self) -> list[tuple[str, str]]:
        """Resolved (workspace, language) pairs for startup warm pre-allocation."""
        targets: list[tuple[str, str]] = []
        seen: set[tuple[str, str]] = set()

        def add(workspace: str, language: str) -> None:
            key = (workspace, language)
            if key not in seen:
                seen.add(key)
                targets.append(key)

        for workspace in self._config.warm_workspaces:
            add(workspace, self._config.warm_language)

        warm_dir = self._config.warm_workspace_dir
        if warm_dir:
            directory = Path(warm_dir)
            if not directory.is_dir():
                log.warning("SOLIDLSPLS_WARM_WORKSPACE_DIR is not a directory: %s", warm_dir)
            else:
                for sub in sorted(directory.iterdir()):
                    if sub.is_dir():
                        add(str(sub.resolve()), self._config.warm_language)

        # honour the workspace allowlist (explicit warm entries from the operator
        # are trusted, but directory-derived entries must respect the roots)
        if self._config.allowed_workspaces:
            allowed = [t for t in targets if workspace_within_roots(t[0], self._config.allowed_workspaces)]
            skipped = len(targets) - len(allowed)
            if skipped:
                log.warning("warm: skipped %d target(s) outside allowed workspace roots", skipped)
            targets = allowed
        return targets

    async def warm_all(self) -> dict[str, Any]:
        """Pre-allocate sessions for all warm targets; per-item results, cap-aware."""
        targets = self.warm_targets()
        self._warm_total = len(targets)
        self._warm_done = 0
        results: list[dict[str, Any]] = []
        activated = 0
        for workspace, language in targets:
            try:
                session = await self.activate(workspace, language)
                results.append({"workspace": workspace, "language": language, "status": "ok", "session_id": session.session_id})
                activated += 1
            except SolidlspServerException as e:
                results.append(
                    {"workspace": workspace, "language": language, "status": "error", "error": e.error_name, "message": e.message}
                )
                log.warning("warm failed for %s (%s): %s", workspace, language, e.message)
            self._warm_done += 1
        log.info("warm pre-allocation done: %d/%d activated (cap %d, %s)", activated, len(targets), self._max_sessions, self._cap_mode)
        return {"total": len(targets), "activated": activated, "max_sessions": self._max_sessions, "results": results}

    def warm_progress(self) -> dict[str, int]:
        return {"warm_total": self._warm_total, "warm_done": self._warm_done}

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
        """Idle eviction + memory-metric maintenance (runs every reaper interval)."""
        while True:
            await asyncio.sleep(self._config.reaper_interval_s)
            try:
                await self.reap_idle()
                SESSION_MEMORY_BYTES.set(child_rss_bytes())
            except Exception:  # pragma: no cover - reaper must never die silently
                log.exception("Reaper/maintenance iteration failed")

    # -------------------------------------------------------------------- status

    def active_count(self) -> int:
        return len(self._sessions)

    @property
    def max_sessions(self) -> int:
        """Effective session cap (explicit or memory-derived)."""
        return self._max_sessions

    @property
    def started_at(self) -> float:
        return self._started_at

    def _touch(self, session: Session) -> None:
        session.last_used = time.time()