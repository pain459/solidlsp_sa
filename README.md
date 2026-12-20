# solidlsp-sa

[![License: MITNC-1.0](https://img.shields.io/badge/License-MITNC--1.0-red.svg)](https://github.com/the-shop/mitnc/blob/main/LICENSE)

Standalone Language Server Protocol framework: a robust LSP client with
per-language server wrappers, extracted ("dismantled") from the MIT-licensed
portion of [oraios/serena](https://github.com/oraios/serena) at commit
`15c49a36`.

The package `solidlsp` manages ~76 language server wrappers (TypeScript,
Python, C#, Java, Rust, Go, ...): it starts each server as a subprocess,
speaks LSP over stdio (Content-Length framing), maintains document/file
state, and exposes high-level queries (symbols, references, definitions,
rename, diagnostics) independent of the underlying server implementation.

## Layout

```
src/solidlsp/            the package (import name: solidlsp)
  serena_compat/         MIT reimplementations of the three serena.util
                         helpers upstream solidlsp imports (match_path,
                         MatchedConsecutiveLines, DotNETUtil) — keeps this
                         package free of any GPL code
src/solidlsp_server/     containerizable web service (FastAPI) exposing the
                         framework as a scalable HTTP API
test/                    framework tests + standalone language tests (msl)
                         + server API/pool tests (test/server/)
test/resources/repos/    sample repositories used by the language tests
examples/demo-lsp/       a from-scratch pygls demo server (independent of
                         this package; has its own pyproject)
Dockerfile               container image for solidlsp_server
docs/server.md           server API reference, configuration, scaling guide
```

## Install

```bash
uv sync            # or: pip install -e .
```

Requires Python >= 3.11. Dependencies are pinned to the versions upstream
serena uses (pygls, lsprotocol, sensai-utils, pathspec, overrides, ...).

## Usage

```python
from solidlsp import SolidLanguageServer
from solidlsp.ls_config import LanguageServerConfig, LanguageServerId

config = LanguageServerConfig(ls_id=LanguageServerId.TYPESCRIPT, ignored_paths=[])
with SolidLanguageServer.create(config, repository_root_path="/path/to/repo").start_server_context() as ls:
    symbols = ls.retrieve_project_symbols_from_all_files()
```

Each language server binary/runtime must be installed separately (the wrappers
document the requirement per language, e.g. `node` for TypeScript, JDK for
Java, .NET runtime for C#).

## Web service (`solidlsp_server`)

The same framework as a containerizable, scalable HTTP service: warm session
pool per `(workspace, language)`, single-flight activation, **memory-adaptive
session capacity** (the cap is derived from the container's cgroup memory
limit ÷ per-session footprint), warm pre-allocation ("mount a folder of 50
repos → 50 LSP processes working"), idle-TTL eviction, Prometheus metrics, and
bearer-token auth. Runtime-free out of the box (the bundled mSL server is pure
Python; measured ~43 MiB RSS per session).

```bash
pip install "solidlsp-sa[server]"
python -m solidlsp_server            # or the solidlsp-server console script
docker build -t solidlsp-server .    # single worker
cd deployments && docker compose up --build   # worker fleet demo (docs/server.md)
```

Full API reference, configuration (`SOLIDLSPLS_*`), memory-adaptive capacity,
warm pre-allocation, and the Docker Compose fleet guide:
[docs/server.md](docs/server.md).

## Tests

```bash
uv run pytest
```

Runs the self-contained framework tests (protocol handler, text utilities,
config, process cleanup, ...) plus the mSL integration suite — mSL's language
server is implemented in pure Python inside this package, so it needs no
external runtime.

The upstream per-language integration suites (python, typescript, java, ...)
run behind a test harness that lives in the serena package and is **not** part
of this standalone package; those directories are ignored at collection time
(see `test/conftest.py`). To run them, install this package into an
environment that also provides serena.

## License

This repository's original work — the `serena_compat` modules, the test
harness (`test/conftest.py`), the packaging, and `examples/demo-lsp` — is
licensed under the [MITNC-1.0](https://github.com/the-shop/mitnc) ("MIT + NO
CLAUDE") license: MIT-style terms for everyone except Anthropic, PBC. See
`LICENSE`.

The extracted upstream sources (`src/solidlsp`, `test/solidlsp`,
`test/resources`) are **MIT** by their respective authors in
[oraios/serena](https://github.com/oraios/serena); their per-file SPDX
headers are preserved unmodified, and the upstream MIT grant continues to
apply to those files. MITNC-1.0 governs the original work of this repository
only; where the two apply to the same file, the file's upstream MIT license
prevails for that file.