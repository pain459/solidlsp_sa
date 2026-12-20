# SPDX-License-Identifier: LicenseRef-MITNC-1.0

"""Configuration parsing tests (SOLIDLSPLS_* environment variables)."""

import pytest

from solidlsp_server.config import ServerConfig


def test_defaults():
    cfg = ServerConfig()
    assert cfg.host == "127.0.0.1"
    assert cfg.port == 8080
    assert cfg.api_key is None
    assert cfg.max_sessions is None  # None = memory-adaptive
    assert cfg.session_idle_ttl_s == 900.0
    assert cfg.allowed_workspaces == ()
    assert cfg.session_footprint_mb == 256.0
    assert cfg.memory_budget_ratio == 0.8
    assert cfg.memory_overhead_mb == 256.0
    assert cfg.warm_language == "msl"


def test_from_env(monkeypatch: pytest.MonkeyPatch):
    monkeypatch.setenv("SOLIDLSPLS_HOST", "0.0.0.0")
    monkeypatch.setenv("SOLIDLSPLS_PORT", "9999")
    monkeypatch.setenv("SOLIDLSPLS_API_KEY", "secret")
    monkeypatch.setenv("SOLIDLSPLS_MAX_SESSIONS", "4")
    monkeypatch.setenv("SOLIDLSPLS_SESSION_IDLE_TTL_S", "30")
    monkeypatch.setenv("SOLIDLSPLS_ALLOWED_WORKSPACES", "/a/repos, /b/repos")
    monkeypatch.setenv("SOLIDLSPLS_SESSION_FOOTPRINT_MB", "32")
    monkeypatch.setenv("SOLIDLSPLS_MEMORY_BUDGET_RATIO", "0.9")
    monkeypatch.setenv("SOLIDLSPLS_MEMORY_OVERHEAD_MB", "128")
    monkeypatch.setenv("SOLIDLSPLS_WARM_WORKSPACES", "/w/one, /w/two")
    monkeypatch.setenv("SOLIDLSPLS_WARM_WORKSPACE_DIR", "/w/dir")
    monkeypatch.setenv("SOLIDLSPLS_WARM_LANGUAGE", "python")
    cfg = ServerConfig.from_env()
    assert cfg.host == "0.0.0.0"
    assert cfg.port == 9999
    assert cfg.api_key == "secret"
    assert cfg.max_sessions == 4
    assert cfg.session_idle_ttl_s == 30.0
    assert cfg.allowed_workspaces == ("/a/repos", "/b/repos")
    assert cfg.session_footprint_mb == 32.0
    assert cfg.memory_budget_ratio == 0.9
    assert cfg.memory_overhead_mb == 128.0
    assert cfg.warm_workspaces == ("/w/one", "/w/two")
    assert cfg.warm_workspace_dir == "/w/dir"
    assert cfg.warm_language == "python"


def test_from_env_empty_api_key_is_none(monkeypatch: pytest.MonkeyPatch):
    monkeypatch.setenv("SOLIDLSPLS_API_KEY", "")
    assert ServerConfig.from_env().api_key is None


def test_data_dir(monkeypatch: pytest.MonkeyPatch, tmp_path):
    assert ServerConfig().data_dir == ""
    assert ServerConfig().resolved_data_dir == ServerConfig.from_env().resolved_data_dir  # env unset: temp default
    monkeypatch.setenv("SOLIDLSPLS_DATA_DIR", str(tmp_path / "data"))
    cfg = ServerConfig.from_env()
    assert cfg.data_dir == str(tmp_path / "data")
    assert cfg.resolved_data_dir == tmp_path / "data"