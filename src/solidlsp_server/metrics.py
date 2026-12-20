# SPDX-License-Identifier: LicenseRef-MITNC-1.0

"""Prometheus metrics (langserv cardinality discipline: bounded label vocabularies only)."""

from prometheus_client import Counter, Gauge, Histogram

# Bounded operation vocabulary (fixed set of endpoint operations).
OPERATIONS = [
    "symbols_document",
    "symbols_tree",
    "definition",
    "references",
    "hover",
    "file",
    "session_create",
    "session_stop",
]

HTTP_REQUESTS = Counter(
    "solidlsp_server_http_requests_total",
    "HTTP requests by method, route template, and status class (bounded labels).",
    ["method", "route", "status"],
)

SESSIONS_ACTIVE = Gauge(
    "solidlsp_server_sessions_active",
    "Number of live language-server sessions.",
)

SESSIONS_TOTAL = Counter(
    "solidlsp_server_sessions_total",
    "Session lifecycle events.",
    ["action"],
)

SESSION_MEMORY_BYTES = Gauge(
    "solidlsp_server_sessions_memory_bytes",
    "Total RSS of all language-server child processes (bytes).",
)

QUERY_DURATION = Histogram(
    "solidlsp_server_query_duration_seconds",
    "Latency of solidlsp operations per session.",
    ["operation"],
    buckets=(0.005, 0.01, 0.025, 0.05, 0.1, 0.25, 0.5, 1.0, 2.5, 5.0, 10.0, 30.0, 60.0),
)