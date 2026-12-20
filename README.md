# solidlsp_sa

standalone, dismantled solidlsp language server setup.

## demo-lsp — a language server built from scratch

A minimal, working LSP server (~250 lines of server + parser code) built with
`pygls` + `lsprotocol`, modeled on the mSL server that ships inside
[serena](https://github.com/oraios/serena) (`src/solidlsp/language_servers/msl_lsp_server.py`).

It targets a tiny demo language (`.demo` files) so you can see every moving
part; replace `src/demo_lsp/parser.py` with your own language's grammar.

## Layout

```
pyproject.toml            deps: pygls==2.1.1, lsprotocol==2025.0.0; entry point demo-lsp
src/demo_lsp/
  parser.py               THE grammar — replace this for your language
  server.py               LSP features + stdio transport
  __main__.py             python -m demo_lsp
scripts/smoke_client.py   raw stdio LSP client (Content-Length framing) for testing
sample/main.demo          sample workspace file
tests/test_parser.py      parser unit tests
```

## Quickstart

```bash
uv sync                              # create .venv, install deps + pytest
uv run pytest -q                     # parser tests
uv run python scripts/smoke_client.py sample   # end-to-end stdio test
```

The smoke client performs a full session — `initialize` → `initialized` →
`didOpen` → `documentSymbol` / `hover` / `definition` / `references` /
`workspace/symbol` → `shutdown` — and prints the results. It speaks the wire
protocol directly (the same framing solidlsp implements in its
`lsp_protocol_handler`), which makes it useful for debugging your server
without an editor.

## Pointing it at your language

1. Rewrite `src/demo_lsp/parser.py`: keep the two public functions
   (`parse_symbols(source) -> list[DocumentSymbol]`, `symbol_name_at(source, line, char) -> str | None`)
   and swap the regexes for a real parser (tree-sitter, etc.).
2. Change `FILE_EXTENSION` in `server.py` (and `_get_all_files`'s scan logic if needed).
3. Rename the package / `LanguageServer("demo-lsp", "0.1.0")` if you like.

## How the server works (the solidlsp lessons baked in)

- **Transport:** `server.start_io()` — JSON-RPC over stdio with
  `Content-Length: N\r\n\r\n` framing. pygls handles it; nothing to implement.
- **Document sync:** pygls 2.x maintains `server.workspace.text_documents`
  automatically (`didOpen` → `workspace.put_text_document` runs before your
  handlers), so handlers always read the latest buffer. No sync bookkeeping needed.
- **Workspace access:** open documents win over disk reads (unsaved buffers are
  fresher); disk scan covers files the client hasn't opened. Paths are
  deduplicated via `normcase(normpath(...))` and `resolve()` (Windows-safe).
- **Robustness:** every feature handler wraps its body in `try/except` and
  returns `[]`/`None` on error — one raising handler must never crash the session.
- **Symbol ranges:** each symbol carries both `range` (whole block/line) and
  `selection_range` (just the name); editors use them differently.
- **Hover:** Markdown `MarkupContent` built from the definition snippet + kind.

## Using it from an editor

Any LSP client can drive it. Neovim (0.10+, no plugin manager needed):

```lua
vim.lsp.start({
  name = "demo-lsp",
  cmd = { "uv", "run", "--directory", "/home/ravik/src_git/solidlsp_sa", "demo-lsp" },
  root_markers = { ".git" },
})
```

Or install it (`uv tool install` / `pip install -e .`) and point any client at
the `demo-lsp` executable.

## Reference

- Template: serena `src/solidlsp/language_servers/msl_lsp_server.py` (pygls 2.x API usage).
- Client side of the same protocol: serena `src/solidlsp/ls_process.py` +
  `src/solidlsp/lsp_protocol_handler/server.py` (framing, request/response futures).
- pygls 2.1.1: `pygls.lsp.server.LanguageServer`, `@server.feature(lsp.METHOD)`,
  `server.workspace`, `server.start_io()`.