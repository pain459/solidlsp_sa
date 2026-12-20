# SPDX-License-Identifier: LicenseRef-MITNC-1.0

"""Session-manager tests: warm pool, single-flight activation, bounds, idle-TTL eviction.

Uses the real mSL language server (pure Python, in-package) against the msl test repo.
"""

import asyncio
import pathlib

import pytest

from solidlsp.ls_config import LanguageServerId
from solidlsp_server.config import ServerConfig
from solidlsp_server.errors import InvalidRequestError, SessionLimitExceededError, SessionNotFoundError
from solidlsp_server.sessions import SessionManager

_WORKSPACE = str(pathlib.Path(__file__).parents[2] / "test" / "resources" / "repos" / "msl" / "test_repo")


def _manager(**overrides) -> SessionManager:
    defaults = dict(max_sessions=4, session_idle_ttl_s=900.0, reaper_interval_s=0.0)
    defaults.update(overrides)
    return SessionManager(ServerConfig(**defaults))


def _flatten_names(symbols) -> set[str]:
    names: set[str] = set()

    def visit(items):
        for s in items:
            names.add(s.get("name", ""))
            visit(s.get("children", []))

    visit(symbols)
    return names


def test_activate_and_query():
    async def run():
        manager = _manager()
        try:
            session = await manager.activate(_WORKSPACE, "msl")
            assert session.ls_id is LanguageServerId.MSL
            assert session.ls.is_running()
            tree = await manager.query(session.session_id, "symbols_tree", lambda ls: ls.request_full_symbol_tree())
            names = _flatten_names(tree)
            assert "greet" in names
            # second activation returns the SAME warm session
            again = await manager.activate(_WORKSPACE, "msl")
            assert again.session_id == session.session_id
            assert len(await manager.list()) == 1
        finally:
            await manager.shutdown()

    asyncio.run(run())


def test_single_flight_activation(tmp_path):
    """Concurrent activations of the same key share one process spawn."""
    async def run():
        manager = _manager()
        try:
            sessions = await asyncio.gather(
                manager.activate(_WORKSPACE, "msl"),
                manager.activate(_WORKSPACE, "msl"),
                manager.activate(_WORKSPACE, "msl"),
            )
            assert len({s.session_id for s in sessions}) == 1
            assert len(await manager.list()) == 1
        finally:
            await manager.shutdown()

    asyncio.run(run())


def test_session_limit_is_explicit(tmp_path):
    async def run():
        manager = _manager(max_sessions=1)
        try:
            await manager.activate(_WORKSPACE, "msl")
            other_workspace = str(tmp_path)
            with pytest.raises(SessionLimitExceededError) as exc_info:
                await manager.activate(other_workspace, "msl")
            assert exc_info.value.status_code == 503
        finally:
            await manager.shutdown()

    asyncio.run(run())


def test_stop_and_unknown_session():
    async def run():
        manager = _manager()
        try:
            session = await manager.activate(_WORKSPACE, "msl")
            await manager.stop(session.session_id)
            assert len(await manager.list()) == 0
            assert not session.ls.is_running()
            with pytest.raises(SessionNotFoundError):
                await manager.get(session.session_id)
        finally:
            await manager.shutdown()

    asyncio.run(run())


def test_idle_ttl_reaping():
    async def run():
        manager = _manager(session_idle_ttl_s=0.0)
        try:
            await manager.activate(_WORKSPACE, "msl")
            assert len(await manager.list()) == 1
            stopped = await manager.reap_idle()
            assert stopped == 1
            assert len(await manager.list()) == 0
        finally:
            await manager.shutdown()

    asyncio.run(run())


def test_unknown_language_is_explicit():
    async def run():
        manager = _manager()
        try:
            with pytest.raises(InvalidRequestError):
                await manager.activate(_WORKSPACE, "no-such-language")
        finally:
            await manager.shutdown()

    asyncio.run(run())


def test_symbol_cache_lives_outside_workspace(tmp_path):
    """solidlsp caches must go to the server data dir, never into the workspace
    (read-only workspace mounts are the deployment norm)."""
    data_dir = tmp_path / "data"

    async def run():
        manager = _manager(data_dir=str(data_dir))
        try:
            session = await manager.activate(_WORKSPACE, "msl")
            tree = await manager.query(session.session_id, "symbols_tree", lambda ls: ls.request_full_symbol_tree())
            assert tree
            cache_dirs = list((data_dir / "projects").glob("*/cache/msl"))
            assert cache_dirs, "symbol cache not found under the server data dir"
        finally:
            await manager.shutdown()

    asyncio.run(run())


# ------------------------------------------------------------ memory-adaptive cap


def test_explicit_cap_mode():
    manager = _manager(max_sessions=2)
    info = manager.cap_info()
    assert info["cap_mode"] == "explicit"
    assert info["max_sessions"] == 2


def test_memory_derived_cap_floors_for_huge_footprint():
    """Without an explicit cap, capacity comes from detected memory; an enormous
    footprint floors the cap to 1 deterministically (host-memory independent)."""
    manager = _manager(max_sessions=None, session_footprint_mb=100_000.0)
    info = manager.cap_info()
    assert info["cap_mode"] in {"auto", "fallback"}
    assert info["max_sessions"] == 1
    if info["cap_mode"] == "auto":
        assert info["memory_limit_bytes"] > 0
        assert info["memory_limit_source"] in {"cgroup-v2", "cgroup-v1", "host"}


# ------------------------------------------------------------------- warm targets


def _make_repos(tmp_path, count: int) -> None:
    for i in range(count):
        (tmp_path / f"repo-{i:02d}").mkdir()


def test_warm_targets_from_directory(tmp_path):
    _make_repos(tmp_path, 3)
    manager = _manager(
        warm_workspace_dir=str(tmp_path),
        warm_language="msl",
        allowed_workspaces=(str(tmp_path),),
    )
    targets = manager.warm_targets()
    assert len(targets) == 3
    assert all(lang == "msl" for _, lang in targets)


def test_warm_targets_respect_allowed_roots(tmp_path):
    _make_repos(tmp_path, 3)
    outside = tmp_path.parent / "elsewhere"  # not under the allowed root
    manager = _manager(warm_workspace_dir=str(tmp_path), allowed_workspaces=(str(outside),))
    assert manager.warm_targets() == []


def test_warm_all_respects_cap(tmp_path):
    _make_repos(tmp_path, 3)

    async def run():
        manager = _manager(max_sessions=2, warm_workspace_dir=str(tmp_path), warm_language="msl", data_dir=str(tmp_path / "data"))
        try:
            summary = await manager.warm_all()
            assert summary["total"] == 3
            assert summary["activated"] == 2
            errors = [r for r in summary["results"] if r["status"] == "error"]
            assert len(errors) == 1
            assert errors[0]["error"] == "session_limit_exceeded"
            assert manager.active_count() == 2
        finally:
            await manager.shutdown()

    asyncio.run(run())