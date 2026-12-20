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
| `SOLIDLSPLS_MAX_SESSIONS` | unset | explicit cap on live language servers (503 beyond); **unset = derived from available memory** (see below) |
| `SOLIDLSPLS_SESSION_FOOTPRINT_MB` | `256` | estimated RAM per session; drives the memory-derived cap. Set from measurement (mSL measured: ~43 MiB RSS, ~34 MiB marginal cgroup cost -> use `40`) |
| `SOLIDLSPLS_MEMORY_BUDGET_RATIO` | `0.8` | fraction of the memory limit usable for sessions |
| `SOLIDLSPLS_MEMORY_OVERHEAD_MB` | `256` | reserved for the server process + safety margin |
| `SOLIDLSPLS_SESSION_IDLE_TTL_S` | `900` | idle eviction threshold |
| `SOLIDLSPLS_REAPER_INTERVAL_S` | `60` | reaper loop period (`0` disables) |
| `SOLIDLSPLS_ALLOWED_WORKSPACES` | unset | comma-separated allowed workspace roots |
| `SOLIDLSPLS_DATA_DIR` | temp-dir default | writable dir for solidlsp symbol caches (kept outside workspaces; mount a volume here to persist caches across restarts) |
| `SOLIDLSPLS_WARM_WORKSPACES` | unset | comma-separated workspaces to pre-allocate at startup |
| `SOLIDLSPLS_WARM_WORKSPACE_DIR` | unset | warm every immediate subdirectory of this dir at startup ("mount a folder of repos") |
| `SOLIDLSPLS_WARM_LANGUAGE` | `msl` | language used for warm pre-allocation |
| `SOLIDLSPLS_LOG_LEVEL` | `INFO` | log level |

## Memory-adaptive capacity

The session cap is a **memory budget computation**, not a magic number:

```
cap = max(1, (memory_limit × SOLIDLSPLS_MEMORY_BUDGET_RATIO − overhead) / session_footprint)
```

`memory_limit` is detected in order: cgroup v2 `memory.max` → cgroup v1
`memory.limit_in_bytes` → host `MemTotal`. Inside a container with
`mem_limit: 3g`, the worker sees exactly its 3 GiB and derives its cap from
it — the same image runs at different densities on different-sized workers
with no config changes. `SOLIDLSPLS_MAX_SESSIONS` always wins when set
(explicit mode); `/status` reports `capacity.cap_mode` (`auto` / `explicit` /
`fallback`) plus the live total RSS of all language-server child processes.

The footprint default (256 MiB) is conservative for unknown/heavier servers.
Set it from **measurement**, not guesswork. Measured on the bundled stack:
each `msl_lsp_server` process holds ~43 MiB RSS, and the marginal cgroup cost
is ~34 MiB (shared interpreter/library pages dedupe inside the container), so
`SOLIDLSPLS_SESSION_FOOTPRINT_MB=40` gives an honest cap — a 3 GiB worker
hosts 55 sessions. Note `child_rss_bytes` in `/status` sums per-process RSS
(shared pages counted per process), so it reads above the container's real
cgroup usage; treat it as an upper bound.

## Warm pre-allocation

"Launch a container with 50 repos → 50 LSP processes working":

- **At startup**: set `SOLIDLSPLS_WARM_WORKSPACE_DIR=/workspaces` (warms every
  subdirectory) or `SOLIDLSPLS_WARM_WORKSPACES=/repo/one,/repo/two`. Warming
  runs in the background so the port opens immediately; `/status` exposes
  `warm_total` / `warm_done` progress. Cap failures are logged explicitly,
  never silent.
- **At runtime**: `POST /warm {"items": [{"workspace": ..., "language": ...}, ...]}`
  pre-allocates a batch; each item returns `ok` (with `session_id`) or an
  explicit `error` (e.g. `session_limit_exceeded`). The batch never aborts
  halfway. This is also the scale-out lever: issue `/warm` per repo through a
  round-robin load balancer and sessions spread across replicas automatically.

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
| POST | `/warm` | batch pre-allocation `{items: [{workspace, language}, ...]}`; per-item results, cap-aware |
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

## Scaling (Docker Compose fleet)

The deployment shape: **one worker container per memory budget**, many warm LSP
processes inside it, capacity derived from the container's own cgroup limit.

### Demo: 50 repos -> 50 LSP processes

```bash
# 1. generate 50 demo repos (gitignored; copies of the msl test repo)
python scripts/make_demo_repos.py --count 50

# 2. bring up one 3 GiB worker; it warms every mounted repo at startup
cd deployments
SOLIDLSPLS_API_KEY=change-me docker compose up --build -d

# 3. verify: capacity, warm progress, and the actual LSP processes
curl -s http://127.0.0.1:8080/status -H 'authorization: Bearer change-me' | jq .capacity
#   {"cap_mode": "auto", "max_sessions": 55, "memory_limit_bytes": 3221225472, ...}
curl -s http://127.0.0.1:8080/status -H 'authorization: Bearer change-me' | jq '{warm_total, warm_done, sessions_active}'
docker compose exec solidlsp-server sh -c 'ps aux | grep -c "[m]sl_lsp_server"'   # -> 50
docker stats --no-stream                                                          # ~1.8 GiB of the 3 GiB limit
```

The worker reads its own `mem_limit` from the cgroup, computes
`(3 GiB × 0.8 − 256 MiB) / 40 MiB = 55` sessions, and warms all 50 repos —
50 `msl_lsp_server` processes doing the work, sized till the memory is full.

### Scaling out

- **More sessions than one worker fits**: raise the worker's `mem_limit`, or
  lower `SOLIDLSPLS_SESSION_FOOTPRINT_MB` for light languages. The cap follows
  automatically — no other config changes.
- **More workers**: `docker compose up --scale solidlsp-server=N` (the compose
  file publishes a port range so replicas don't collide). Replicas are
  independent: each creates sessions on demand. To spread a repo set across
  replicas, issue `POST /warm` per repo (or in small batches) through a
  round-robin load balancer — DNS round-robin distributes the requests and the
  sessions land on different workers. Sticky client routing (session ids only
  exist on the replica that created them) or a dispatching gateway is the
  next layer when needed.
- **Session density**: budget RAM per live session, not per request — and
  measure it. Light servers (mSL: ~43 MiB RSS, ~34 MiB marginal) allow dozens
  per GiB; heavy servers (JDT LS-class: GiB-scale) need high footprint values
  or dedicated workers — set `SOLIDLSPLS_SESSION_FOOTPRINT_MB` per deployment
  so the cap math stays honest.
- **Revision-correct semantics**: point workspaces at immutable snapshot
  directories (e.g. `snapshots/<repo>/<commit>`) and semantics are pinned to
  the revision; no cache invalidation needed.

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