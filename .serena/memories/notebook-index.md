# notebook-index — hot set (titles + one-line descriptions)

Open Notebook: `notebook:smtbg4w5d1fjpu3ajrw8` (solidlsp_sa). Full catalog: Index note
`Index - solidlsp_sa - Note Index` (`note:232xiniknxa8xd5er44s`). This index is the
most-used notes only.

## Navigation & procedures
- **Index - solidlsp_sa - Note Index** — complete catalog of all notes by type with IDs.
- **Runbook - solidlsp_sa - Build, Test, Run** (`note:402ilf5rblwjjfc9puf3`) — verified procedures: `uv run pytest` (284 pass), `uv build`, wheel verification, Docker build/run, fleet demo (compose + demo repos + low-memory failure mode); includes wheel checksums (0.1.0).
- **Session - 2026-12-20 - solidlsp_sa standalone extraction** (`note:00l0it5pnbvc73eyqcme`) — extraction + license + wheel + server build history; Resume Here at the end.

## Architecture & code
- **Code Map - solidlsp_sa - solidlsp_server web service** (`note:jbdui0wyfm1a1jjs6nwt`) — REST service: warm pool, single-flight activation, idle-TTL, metrics, auth; memory-adaptive capacity (cgroup-derived cap), warm pre-allocation (env + POST /warm), Docker Compose fleet; canonical snippets; verified 858d5a9.
- **Decision - solidlsp_sa - MITNC-1.0 license with upstream MIT preserved** (`note:0ehmseiqvq085fufgqb3`) — licensing boundary for repo-original vs extracted files.
- **Ref - solidlsp_sa - Standalone Extraction and Scaling Guide (Verified)** (`note:cmsq440oxjbt9hpztz7r`) — fact-checked extraction guide; corrected API sample; serena import gap; scaling posture.

## Traps
- **Gotcha - solidlsp_sa - symbol tree cycles and read-only-workspace caches** (`note:5dsbqkiru5gciw5h1zhx`) — cyclic parent links + SymbolBody str() recursion; cache-dir redirection via SOLIDLSPLS_DATA_DIR.
- **Gotcha - solidlsp_sa - measure per-session memory footprint, never guess** (`note:kir2kccgs9lt79edrq9o`) — mSL real footprint ~43 MiB RSS / ~34 MiB marginal (early 4 MiB estimate wrong); child_rss_bytes double-counts shared pages; verify density empirically.

## Related (other notebooks)
- **Plan - langserv - solidlsp_sa semantic engine integration (DEFERRED)** (`note:muvjj176s2qmhkq12xgb`, langserv notebook `notebook:cbtnil1cc1f5s8igcd7t`) — owner-deferred integration decision (options A/B/C, updated 2026-12-20 with solidlsp_server sub-shapes A1/A2).