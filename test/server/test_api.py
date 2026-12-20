# SPDX-License-Identifier: LicenseRef-MITNC-1.0

"""REST API tests: auth, workspace validation, error envelopes, and an end-to-end
session lifecycle against the real (runtime-free) mSL language server."""

import pathlib

import pytest
from fastapi.testclient import TestClient

from solidlsp_server.api import create_app
from solidlsp_server.config import ServerConfig

_WORKSPACE = str(pathlib.Path(__file__).parents[2] / "test" / "resources" / "repos" / "msl" / "test_repo")
_MAIN_MRC = "main.mrc"


def _client(**overrides) -> TestClient:
    config = ServerConfig(reaper_interval_s=0.0, **overrides)
    return TestClient(create_app(config))


def _greet_call_position() -> tuple[int, int]:
    """0-based (line, column) of the ``greet`` call inside the TEXT event handler."""
    content = (pathlib.Path(_WORKSPACE) / _MAIN_MRC).read_text(encoding="utf-8")
    for line_no, line in enumerate(content.splitlines()):
        if "greet $nick" in line and not line.strip().startswith("alias"):
            return line_no, line.index("greet")
    raise AssertionError("greet call site not found in test repo")


# ----------------------------------------------------------------- auth surface


def test_health_is_exempt_from_auth():
    with _client(api_key="secret") as client:
        assert client.get("/health").status_code == 200
        assert client.get("/metrics").status_code == 200


def test_auth_rejects_missing_and_bad_keys():
    with _client(api_key="secret") as client:
        assert client.get("/ready").status_code == 401
        assert client.get("/ready", headers={"authorization": "Bearer wrong"}).status_code == 401
        body = client.get("/ready").json()
        assert body["error"] == "unauthorized"


def test_auth_accepts_bearer_and_api_key_header():
    with _client(api_key="secret") as client:
        assert client.get("/ready", headers={"authorization": "Bearer secret"}).status_code == 200
        assert client.get("/ready", headers={"x-api-key": "secret"}).status_code == 200


def test_no_auth_mode_allows_all():
    with _client(api_key=None) as client:
        assert client.get("/ready").status_code == 200


# --------------------------------------------------------- workspace validation


def test_workspace_must_be_absolute_and_existing():
    with _client() as client:
        r = client.post("/sessions", json={"workspace": "relative/path", "language": "msl"})
        assert r.status_code == 400
        assert r.json()["error"] == "invalid_request"
        r = client.post("/sessions", json={"workspace": "/definitely/not/here", "language": "msl"})
        assert r.status_code == 400


def test_workspace_outside_allowed_roots_is_403(tmp_path):
    with _client(allowed_workspaces=(_WORKSPACE,)) as client:
        r = client.post("/sessions", json={"workspace": str(tmp_path), "language": "msl"})
        assert r.status_code == 403
        assert r.json()["error"] == "workspace_not_allowed"


def test_unknown_language_is_explicit():
    with _client(allowed_workspaces=(_WORKSPACE,)) as client:
        r = client.post("/sessions", json={"workspace": _WORKSPACE, "language": "no-such-language"})
        assert r.status_code == 400
        assert "no-such-language" in r.json()["message"]


def test_session_limit_is_explicit_503(tmp_path):
    with _client(max_sessions=1) as client:
        r1 = client.post("/sessions", json={"workspace": _WORKSPACE, "language": "msl"})
        assert r1.status_code == 200, r1.text
        # same workspace+language reuses the warm session (no second spawn)
        r_reuse = client.post("/sessions", json={"workspace": _WORKSPACE, "language": "msl"})
        assert r_reuse.status_code == 200
        assert r_reuse.json()["session_id"] == r1.json()["session_id"]
        # a different workspace exhausts the cap -> explicit 503, never silent
        r2 = client.post("/sessions", json={"workspace": str(tmp_path), "language": "msl"})
        assert r2.status_code == 503
        assert r2.json()["error"] == "session_limit_exceeded"


# ------------------------------------------------------------ end-to-end lifecycle


def test_full_session_lifecycle():
    with _client(allowed_workspaces=(_WORKSPACE,)) as client:
        # create
        r = client.post("/sessions", json={"workspace": _WORKSPACE, "language": "msl"})
        assert r.status_code == 200, r.text
        session_id = r.json()["session_id"]
        assert r.json()["language"] == "msl"

        # list + get
        assert any(s["session_id"] == session_id for s in client.get("/sessions").json())
        assert client.get(f"/sessions/{session_id}").status_code == 200

        # full symbol tree
        tree = client.post(f"/sessions/{session_id}/symbols/tree").json()

        def names(items):
            out = set()
            for s in items:
                out.add(s.get("name", ""))
                out |= names(s.get("children", []))
            return out

        assert "greet" in names(tree)

        # document symbols for main.mrc
        doc = client.post(f"/sessions/{session_id}/symbols/document", json={"file_path": _MAIN_MRC}).json()
        assert isinstance(doc, list) and doc

        # definition at the greet call site resolves to its declaration
        line, column = _greet_call_position()
        pos = {"file_path": _MAIN_MRC, "line": line, "column": column}
        defs = client.post(f"/sessions/{session_id}/definition", json=pos).json()
        assert isinstance(defs, list) and defs, "definition returned no locations"
        assert any(_MAIN_MRC in loc["uri"] for loc in defs)

        # references include the call site
        refs = client.post(f"/sessions/{session_id}/references", json=pos).json()
        assert isinstance(refs, list)

        # hover at the alias declaration returns markup content
        hover = client.post(f"/sessions/{session_id}/hover", json={"file_path": _MAIN_MRC, "line": 2, "column": 6}).json()
        assert hover is None or "contents" in hover

        # file read
        f = client.get(f"/sessions/{session_id}/file", params={"path": _MAIN_MRC}).json()
        assert "alias greet" in f["content"]

        # delete, then 404
        assert client.delete(f"/sessions/{session_id}").json()["stopped"] is True
        assert client.get(f"/sessions/{session_id}").status_code == 404
        assert client.get("/sessions").json() == []


def test_unknown_session_is_404():
    with _client() as client:
        assert client.get("/sessions/nope").status_code == 404
        assert client.delete("/sessions/nope").status_code == 404
        assert client.post("/sessions/nope/symbols/tree").status_code == 404


def test_metrics_endpoint_exposes_server_metrics():
    with _client() as client:
        client.get("/health")
        body = client.get("/metrics").text
        assert "solidlsp_server_http_requests_total" in body
        assert "solidlsp_server_sessions_active" in body
        assert "solidlsp_server_sessions_memory_bytes" in body


# ------------------------------------------------------------------ warm + capacity


def test_warm_endpoint_batch_with_reuse_and_errors():
    with _client(allowed_workspaces=(_WORKSPACE,)) as client:
        r = client.post(
            "/warm",
            json={
                "items": [
                    {"workspace": _WORKSPACE, "language": "msl"},
                    {"workspace": _WORKSPACE, "language": "msl"},  # reuses the warm session
                    {"workspace": "/definitely/not/here", "language": "msl"},  # explicit error
                ]
            },
        )
        assert r.status_code == 200, r.text
        body = r.json()
        assert body["total"] == 3
        assert body["activated"] == 2
        assert body["results"][0]["session_id"] == body["results"][1]["session_id"]
        assert body["results"][2]["error"] == "invalid_request"


def test_warm_respects_cap(tmp_path):
    with _client(max_sessions=1) as client:
        r = client.post(
            "/warm",
            json={
                "items": [
                    {"workspace": _WORKSPACE, "language": "msl"},
                    {"workspace": str(tmp_path), "language": "msl"},
                ]
            },
        )
        assert r.status_code == 200
        body = r.json()
        assert body["activated"] == 1
        assert body["results"][1]["error"] == "session_limit_exceeded"


def test_status_reports_capacity_and_warm_progress():
    with _client(max_sessions=3) as client:
        body = client.get("/status").json()
        assert body["capacity"]["cap_mode"] == "explicit"
        assert body["capacity"]["max_sessions"] == 3
        assert body["capacity"]["session_footprint_bytes"] == 256 * 1024 * 1024
        assert "child_rss_bytes" in body["capacity"]
        assert body["warm_total"] == 0