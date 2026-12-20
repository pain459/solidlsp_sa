# solidlsp server

A containerizable, scalable web service wrapping the `solidlsp` LSP framework.
It turns solidlsp's synchronous, in-process language-server clients into a
stateless HTTP service you can run behind a load balancer, with the operating
principles borrowed from the langserv worker platform:

- **Warm session pool** — a language server is started once per
  `(workspace, language)` and reused across requests; never one process per request.
- **Single-flight activation** — concurrent requests for the same session share
  one process spawn; failures propagate to every waiter.
- **Bounded concurrency** — live language servers are capped
  (`SOLIDLSPLS_MAX_SESSIONS`); exceeding the cap is an explicit `503`, never a
  silent downgrade.
- **Idle-TTL eviction** — a background reaper stops sessions idle longer than
  `SOLIDLSPLS_SESSION_IDLE_TTL_S`, reclaiming process memory.
- **Explicit health surface** — `/health`, `/ready`, `/status`, `/metrics`.
- **Fail-closed auth** — bearer-token API key; `/health` and `/metrics` stay
  exempt so probes and scrapers work.

## Run

### Locally (development)

```bash
uv sync
uv run python -m solidlsp_server          # or: solidlsp-server (console script)
```

Unset `SOLIDLSPLS_API_KEY` runs unauthenticated (development mode only; the
server logs a warning). Set it in every real deployment.

### Docker

```bash
docker build -t solidlsp-server .

docker run --rm -p 8080:8080 \
  -e SOLIDLSPLS_API_KEY=change-me \
  -e SOLIDLSPLS_ALLOWED_WORKSPACES=/workspaces \
  -v /path/to/repos:/workspaces:ro \
  solidlsp-server
```

Mount repositories **read-only**: sessions only read from the workspace.
solidlsp's symbol caches live in `SOLIDLSPLS_DATA_DIR` (default: a temp dir),
never inside the workspace — mount a volume there to keep caches warm across
container restarts.
`SOLIDLSPLS_ALLOWED_WORKSPACES` restricts session creation to the mounted root
(and its descendants); without it, any absolute path on the host/container is
accepted.

## Configuration

All variables are prefixed `SOLIDLSPLS_`:

| Variable | Default | Meaning |
|---|---|---|
| `SOLIDLSPLS_HOST` | `127.0.0.1` | bind address (`0.0.0.0` in the image) |
| `SOLIDLSPLS_PORT` | `8080` | bind port |
| `SOLIDLSPLS_API_KEY` | unset | bearer token; unset = unauthenticated dev mode |
| `SOLIDLSPLS_MAX_SESSIONS` | `16` | cap on live language servers (503 beyond) |
| `SOLIDLSPLS_SESSION_IDLE_TTL_S` | `900` | idle eviction threshold |
| `SOLIDLSPLS_REAPER_INTERVAL_S` | `60` | reaper loop period (`0` disables) |
| `SOLIDLSPLS_ALLOWED_WORKSPACES` | unset | comma-separated allowed workspace roots |
| `SOLIDLSPLS_DATA_DIR` | temp-dir default | writable dir for solidlsp symbol caches (kept outside workspaces; mount a volume here to persist caches across restarts) |
| `SOLIDLSPLS_LOG_LEVEL` | `INFO` | log level |

## API

Auth: `Authorization: Bearer <key>` or `X-API-Key: <key>` (except `/health`,
`/metrics`). All errors return `{"error", "message", "details"}`.

| Method | Path | Purpose |
|---|---|---|
| GET | `/health` | liveness (no auth) |
| GET | `/ready` | readiness + active session count |
| GET | `/status` | version, uptime, pool config |
| GET | `/metrics` | Prometheus metrics (no auth) |
| POST | `/sessions` | create/reuse warm session `{workspace, language}` |
| GET | `/sessions` | list active sessions |
| GET | `/sessions/{id}` | session info |
| DELETE | `/sessions/{id}` | stop a session |
| POST | `/sessions/{id}/symbols/document` | document symbol overview `{file_path}` |
| POST | `/sessions/{id}/symbols/tree` | full project symbol tree |
| POST | `/sessions/{id}/definition` | go-to-definition `{file_path, line, column}` (0-based LSP coords) |
| POST | `/sessions/{id}/references` | find references `{file_path, line, column}` |
| POST | `/sessions/{id}/hover` | hover info `{file_path, line, column}` |
| GET | `/sessions/{id}/file?path=...` | raw file content |

Example:

```bash
KEY=change-me
BASE=http://127.0.0.1:8080

SID=$(curl -s -X POST $BASE/sessions -H "authorization: Bearer $KEY" \
  -H 'content-type: application/json' \
  -d '{"workspace": "/workspaces/my-repo", "language": "msl"}' | jq -r .session_id)

curl -s -X POST $BASE/sessions/$SID/symbols/tree -H "authorization: Bearer $KEY" | jq '.[].name'
curl -s -X POST $BASE/sessions/$SID/definition -H "authorization: Bearer $KEY" \
  -H 'content-type: application/json' \
  -d '{"file_path": "main.mrc", "line": 13, "column": 2}' | jq
curl -s -X DELETE $BASE/sessions/$SID -H "authorization: Bearer $KEY"
```

`language` is a `LanguageServerId` key (e.g. `msl`, `python`, `typescript`,
`go`, `rust`, ... — 80 total). Unknown languages are an explicit `400`.

Result shapes: symbol trees/overviews are lists of symbol nodes
(`name`, `kind`, `location`, `children`; nested nodes also carry `parent` and
`body`). Because the in-memory tree is cyclic (`parent` links back up),
serialized `parent` values are the string `"<cycle>"`. `body` serializes to
`{"text": ...}`. Definitions/references are lists of LSP `Location` dicts
(`uri`, `range`). Hover is LSP `Hover` or `null`.

## Scaling

- **Horizontal**: the service is stateless except for live language-server
  sessions. Run N replicas behind a load balancer; each replica bounds its own
  sessions. Sessions are per-replica (a session id only exists on the replica
  that created it) — route sticky per client, or let callers create sessions on
  any replica (cheap: runtime-free servers start in <1s).
- **Session density**: budget RAM per live session, not per request. Light
  servers (mSL: ~4 MiB measured) allow hundreds of sessions per replica; heavy
  servers (JDT LS-class: GiB-scale) need per-language caps — run them in
  dedicated replicas sized for their footprint.
- **Revision-correct semantics**: point `workspace` at immutable snapshot
  directories (e.g. `snapshots/<repo>/<commit>`) and semantics are pinned to
  the revision; no cache invalidation needed.
- **Cold starts**: see below.

## Language runtimes

The bundled mSL server is pure Python and needs nothing extra. Other language
servers require their runtime (node for TypeScript, JDK for Java, .NET for C#,
...) in the image. Two options:

1. **Extend the Dockerfile** with the runtime and let solidlsp resolve the
   server command (dependency providers download binaries on first use —
   acceptable behind a proxy, bad for restricted egress).
2. **Pre-bake at build time** (langserv `provision_engines.py` pattern): run a
   one-off activation during `docker build` so the image ships the server
   distribution, then pin it via per-wrapper settings (`SolidLSPSettings.
   ls_specific_settings`, e.g. `ls_path`) so workers start without outbound
   network calls.

## Security notes

- Always set `SOLIDLSPLS_API_KEY` outside development; the server logs a
  warning when unset.
- Set `SOLIDLSPLS_ALLOWED_WORKSPACES` and mount workspaces read-only; without
  the allowlist, any path readable by the (non-root) container user can be
  opened as a session.
- Put TLS termination and rate limiting in front (reverse proxy / gateway);
  the service itself does not terminate TLS.