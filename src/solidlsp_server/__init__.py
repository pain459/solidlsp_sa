# SPDX-License-Identifier: LicenseRef-MITNC-1.0

"""solidlsp server: a containerizable, scalable web service wrapping the solidlsp LSP framework.

Design principles (borrowed from the langserv worker platform):

- **Warm session pool**: ``SolidLanguageServer`` instances are kept alive per
  ``(workspace, language)`` and reused across requests - never one process per request.
- **Single-flight activation**: concurrent requests for the same session key share
  one activation; failures propagate to every waiter.
- **Bounded concurrency**: the number of live language servers is capped
  (``SOLIDLSPLS_MAX_SESSIONS``); exceeding the cap is an explicit 503, never a silent downgrade.
- **Idle-TTL eviction**: a background reaper stops sessions that have not been
  used for ``SOLIDLSPLS_SESSION_IDLE_TTL_S``, reclaiming process memory.
- **Explicit health surface**: ``/health``, ``/ready``, ``/status``, ``/metrics``.
- **Fail-closed auth**: bearer-token API key (``SOLIDLSPLS_API_KEY``); health and
  metrics endpoints stay exempt.
"""

from .api import create_app
from .config import ServerConfig
from .sessions import Session, SessionManager
from .version import __version__

__all__ = ["create_app", "ServerConfig", "Session", "SessionManager", "__version__"]