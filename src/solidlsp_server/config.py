# SPDX-License-Identifier: LicenseRef-MITNC-1.0

"""Environment-driven configuration (all variables prefixed ``SOLIDLSPLS_``)."""

import os
import tempfile
from dataclasses import dataclass
from pathlib import Path


@dataclass(frozen=True)
class ServerConfig:
    """Server configuration. Every threshold is configurable; nothing downgrades silently."""

    host: str = "127.0.0.1"
    port: int = 8080
    api_key: str | None = None
    max_sessions: int | None = None
    """Explicit cap on live language servers (None: derived from available memory -
    see session_footprint_mb / memory_budget_ratio / memory_overhead_mb)."""
    session_idle_ttl_s: float = 900.0
    reaper_interval_s: float = 60.0
    allowed_workspaces: tuple[str, ...] = ()
    data_dir: str = ""
    """Writable directory for solidlsp project data (symbol caches). Empty: a
    server-managed default under the system temp directory. Kept outside the
    workspace so read-only workspace mounts work."""

    # memory-adaptive capacity
    session_footprint_mb: float = 256.0
    """Estimated RAM per language-server session (conservative default for
    unknown/heavier servers; light pure-Python servers like mSL need far less -
    lower this to raise session density)."""
    memory_budget_ratio: float = 0.8
    """Fraction of the detected memory limit usable for sessions."""
    memory_overhead_mb: float = 256.0
    """Reserved for the server process itself plus safety margin."""

    # warm pre-allocation (launch-time)
    warm_workspaces: tuple[str, ...] = ()
    """Explicit workspaces to warm at startup (comma-separated SOLIDLSPLS_WARM_WORKSPACES)."""
    warm_workspace_dir: str = ""
    """Warm every immediate subdirectory of this directory at startup (the
    'mount a folder of repos' deployment shape)."""
    warm_language: str = "msl"
    """Language used for warm pre-allocation (all warm workspaces share it)."""

    @property
    def resolved_data_dir(self) -> Path:
        if self.data_dir:
            return Path(self.data_dir)
        return Path(tempfile.gettempdir()) / f"solidlsp-server-{os.getuid()}"

    @property
    def session_footprint_bytes(self) -> float:
        return self.session_footprint_mb * 1024 * 1024

    @property
    def memory_overhead_bytes(self) -> float:
        return self.memory_overhead_mb * 1024 * 1024

    @classmethod
    def from_env(cls) -> "ServerConfig":
        max_sessions_raw = os.environ.get("SOLIDLSPLS_MAX_SESSIONS", "").strip()
        return cls(
            host=os.environ.get("SOLIDLSPLS_HOST", "127.0.0.1"),
            port=int(os.environ.get("SOLIDLSPLS_PORT", "8080")),
            api_key=os.environ.get("SOLIDLSPLS_API_KEY") or None,
            max_sessions=int(max_sessions_raw) if max_sessions_raw else None,
            session_idle_ttl_s=float(os.environ.get("SOLIDLSPLS_SESSION_IDLE_TTL_S", "900")),
            reaper_interval_s=float(os.environ.get("SOLIDLSPLS_REAPER_INTERVAL_S", "60")),
            allowed_workspaces=tuple(
                p.strip() for p in os.environ.get("SOLIDLSPLS_ALLOWED_WORKSPACES", "").split(",") if p.strip()
            ),
            data_dir=os.environ.get("SOLIDLSPLS_DATA_DIR", ""),
            session_footprint_mb=float(os.environ.get("SOLIDLSPLS_SESSION_FOOTPRINT_MB", "256")),
            memory_budget_ratio=float(os.environ.get("SOLIDLSPLS_MEMORY_BUDGET_RATIO", "0.8")),
            memory_overhead_mb=float(os.environ.get("SOLIDLSPLS_MEMORY_OVERHEAD_MB", "256")),
            warm_workspaces=tuple(
                p.strip() for p in os.environ.get("SOLIDLSPLS_WARM_WORKSPACES", "").split(",") if p.strip()
            ),
            warm_workspace_dir=os.environ.get("SOLIDLSPLS_WARM_WORKSPACE_DIR", "").strip(),
            warm_language=os.environ.get("SOLIDLSPLS_WARM_LANGUAGE", "msl").strip() or "msl",
        )