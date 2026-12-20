# SPDX-License-Identifier: LicenseRef-MITNC-1.0

"""Memory-aware session capacity.

A worker container's session cap is derived from its *available* memory, not a
fixed number: read the cgroup memory limit (container) or the host's total
memory (bare host), subtract a safety overhead, and divide by the estimated
per-session footprint. An explicitly configured ``SOLIDLSPLS_MAX_SESSIONS``
always wins over the computed value.
"""

import logging
import os
from dataclasses import dataclass
from pathlib import Path

import psutil

log = logging.getLogger(__name__)

_CGROUP_V2_MAX = Path("/sys/fs/cgroup/memory.max")
_CGROUP_V1_LIMIT = Path("/sys/fs/cgroup/memory/memory.limit_in_bytes")
_MEMINFO = Path("/proc/meminfo")

# cgroup v1 reports "unlimited" as a value near PAGE_COUNTER_MAX
_CGROUP_V1_UNLIMITED = 1 << 62


@dataclass(frozen=True)
class MemoryInfo:
    limit_bytes: int
    source: str  # "cgroup-v2" | "cgroup-v1" | "host"


def detect_memory_limit(
    cgroup_v2_max: Path = _CGROUP_V2_MAX,
    cgroup_v1_limit: Path = _CGROUP_V1_LIMIT,
    meminfo: Path = _MEMINFO,
) -> MemoryInfo:
    """Detect the memory limit governing this process.

    Order: cgroup v2 ``memory.max`` -> cgroup v1 ``memory.limit_in_bytes`` ->
    host ``MemTotal`` (bare-host fallback). A container running under a cgroup
    limit gets exactly its limit; unlimited cgroups fall through to the host.
    """
    # cgroup v2
    try:
        raw = cgroup_v2_max.read_text().strip()
        if raw != "max":
            limit = int(raw)
            if limit > 0:
                return MemoryInfo(limit_bytes=limit, source="cgroup-v2")
    except (OSError, ValueError):
        pass

    # cgroup v1
    try:
        limit = int(cgroup_v1_limit.read_text().strip())
        if 0 < limit < _CGROUP_V1_UNLIMITED:
            return MemoryInfo(limit_bytes=limit, source="cgroup-v1")
    except (OSError, ValueError):
        pass

    # host fallback
    try:
        for line in meminfo.read_text().splitlines():
            if line.startswith("MemTotal:"):
                kb = int(line.split()[1])
                return MemoryInfo(limit_bytes=kb * 1024, source="host")
    except (OSError, ValueError, IndexError):
        pass

    raise RuntimeError("could not detect a memory limit (cgroup v2/v1 and /proc/meminfo all unreadable)")


def compute_max_sessions(memory: MemoryInfo, footprint_bytes: float, budget_ratio: float, overhead_bytes: float) -> int:
    """Sessions that fit in the usable memory budget; at least 1.

    ``usable = limit * budget_ratio - overhead``; ``cap = max(1, usable // footprint)``.
    """
    usable = memory.limit_bytes * budget_ratio - overhead_bytes
    cap = int(usable // footprint_bytes)
    return max(1, cap)


def child_rss_bytes() -> int:
    """Total RSS of all child processes (recursive), in bytes.

    The language servers are children of this process (possibly grandchildren
    for runtimes that fork). Best-effort: processes that exit mid-scan are skipped.
    """
    try:
        children = psutil.Process(os.getpid()).children(recursive=True)
    except psutil.Error:
        return 0
    total = 0
    for child in children:
        try:
            total += child.memory_info().rss
        except psutil.Error:
            continue
    return total