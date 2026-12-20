# SPDX-License-Identifier: LicenseRef-MITNC-1.0

"""Memory detection and capacity math (injectable paths, no real cgroup needed)."""

import pytest

from solidlsp_server.memory import MemoryInfo, compute_max_sessions, detect_memory_limit


def _write(tmp_path, name: str, content: str):
    p = tmp_path / name
    p.write_text(content)
    return p


def _empty(tmp_path):
    """Paths that do not exist (unreadable -> fall through)."""
    return tmp_path / "no-v2", tmp_path / "no-v1", tmp_path / "no-meminfo"


def test_cgroup_v2_limit():
    import tempfile
    from pathlib import Path

    with tempfile.TemporaryDirectory() as d:
        v2 = _write(Path(d), "memory.max", "4294967296\n")
        _, v1, meminfo = _empty(Path(d))
        info = detect_memory_limit(cgroup_v2_max=v2, cgroup_v1_limit=v1, meminfo=meminfo)
        assert info == MemoryInfo(limit_bytes=4294967296, source="cgroup-v2")


def test_cgroup_v2_unlimited_falls_through_to_v1():
    import tempfile
    from pathlib import Path

    with tempfile.TemporaryDirectory() as d:
        v2 = _write(Path(d), "memory.max", "max\n")
        v1 = _write(Path(d), "memory.limit_in_bytes", "2147483648\n")
        _, _, meminfo = _empty(Path(d))
        info = detect_memory_limit(cgroup_v2_max=v2, cgroup_v1_limit=v1, meminfo=meminfo)
        assert info == MemoryInfo(limit_bytes=2147483648, source="cgroup-v1")


def test_cgroup_v1_unlimited_falls_through_to_host():
    import tempfile
    from pathlib import Path

    with tempfile.TemporaryDirectory() as d:
        base = Path(d)
        v2 = base / "no-memory.max"
        v1 = _write(base, "memory.limit_in_bytes", str(1 << 62))  # "unlimited" sentinel
        meminfo = _write(base, "meminfo", "MemTotal:       16384000 kB\nMemFree:  1000 kB\n")
        info = detect_memory_limit(cgroup_v2_max=v2, cgroup_v1_limit=v1, meminfo=meminfo)
        assert info == MemoryInfo(limit_bytes=16384000 * 1024, source="host")


def test_all_unreadable_raises():
    import tempfile
    from pathlib import Path

    with tempfile.TemporaryDirectory() as d:
        v2, v1, meminfo = _empty(Path(d))
        with pytest.raises(RuntimeError, match="could not detect a memory limit"):
            detect_memory_limit(cgroup_v2_max=v2, cgroup_v1_limit=v1, meminfo=meminfo)


def test_real_host_detection_works():
    # this is a Linux host: /proc/meminfo must be readable end-to-end
    info = detect_memory_limit()
    assert info.limit_bytes > 0
    assert info.source in {"cgroup-v2", "cgroup-v1", "host"}


def test_compute_max_sessions():
    mem = MemoryInfo(limit_bytes=3 * 1024**3, source="cgroup-v2")
    # usable = 3072 MiB * 0.8 - 256 MiB = 2201 MiB; footprint 32 MiB -> 68
    assert compute_max_sessions(mem, 32 * 1024 * 1024, 0.8, 256 * 1024 * 1024) == 68


def test_compute_max_sessions_floors_at_one():
    mem = MemoryInfo(limit_bytes=128 * 1024 * 1024, source="cgroup-v2")
    # usable = 102 MiB - 256 MiB < 0 -> still at least one session
    assert compute_max_sessions(mem, 256 * 1024 * 1024, 0.8, 256 * 1024 * 1024) == 1


def test_child_rss_bytes_is_safe():
    from solidlsp_server.memory import child_rss_bytes

    assert child_rss_bytes() >= 0  # no children in a bare pytest worker -> 0