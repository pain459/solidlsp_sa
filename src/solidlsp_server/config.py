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
    max_sessions: int = 16
    session_idle_ttl_s: float = 900.0
    reaper_interval_s: float = 60.0
    allowed_workspaces: tuple[str, ...] = ()
    data_dir: str = ""
    """Writable directory for solidlsp project data (symbol caches). Empty: a
    server-managed default under the system temp directory. Kept outside the
    workspace so read-only workspace mounts work."""

    @property
    def resolved_data_dir(self) -> Path:
        if self.data_dir:
            return Path(self.data_dir)
        return Path(tempfile.gettempdir()) / f"solidlsp-server-{os.getuid()}"

    @classmethod
    def from_env(cls) -> "ServerConfig":
        return cls(
            host=os.environ.get("SOLIDLSPLS_HOST", "127.0.0.1"),
            port=int(os.environ.get("SOLIDLSPLS_PORT", "8080")),
            api_key=os.environ.get("SOLIDLSPLS_API_KEY") or None,
            max_sessions=int(os.environ.get("SOLIDLSPLS_MAX_SESSIONS", "16")),
            session_idle_ttl_s=float(os.environ.get("SOLIDLSPLS_SESSION_IDLE_TTL_S", "900")),
            reaper_interval_s=float(os.environ.get("SOLIDLSPLS_REAPER_INTERVAL_S", "60")),
            allowed_workspaces=tuple(
                p.strip() for p in os.environ.get("SOLIDLSPLS_ALLOWED_WORKSPACES", "").split(",") if p.strip()
            ),
            data_dir=os.environ.get("SOLIDLSPLS_DATA_DIR", ""),
        )