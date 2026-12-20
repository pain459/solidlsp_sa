# SPDX-License-Identifier: LicenseRef-MITNC-1.0
"""Minimal LSP client for smoke-testing demo-lsp over stdio.

Speaks the wire protocol directly (Content-Length framing + JSON-RPC),
mirroring what solidlsp's lsp_protocol_handler/server.py does, so you can
exercise the server without an editor.

Usage (from the project root):
    uv run python scripts/smoke_client.py [workspace-dir]

Defaults to ./sample if no workspace dir is given.
"""

import itertools
import json
import pathlib
import subprocess
import sys
import threading
import time


class LspClient:
    def __init__(self, cmd: list[str]):
        self._proc = subprocess.Popen(
            cmd, stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL
        )
        self._ids = itertools.count(1)
        self._responses: dict[int, dict] = {}
        self._notifications: list[dict] = []
        self._cv = threading.Condition()
        threading.Thread(target=self._read_loop, daemon=True).start()

    def _write(self, payload: dict) -> None:
        body = json.dumps(payload, separators=(",", ":")).encode("utf-8")
        # NOTE: only Content-Length is sent, like solidlsp does (extra headers
        # can make some servers drop the message).
        header = f"Content-Length: {len(body)}\r\n\r\n".encode("ascii")
        self._proc.stdin.write(header + body)
        self._proc.stdin.flush()

    def _read_loop(self) -> None:
        stdout = self._proc.stdout
        while True:
            length = None
            while True:
                line = stdout.readline()
                if not line:
                    return
                if line.strip() == b"":
                    break
                if line.lower().startswith(b"content-length"):
                    length = int(line.split(b":", 1)[1])
            if length is None:
                continue
            msg = json.loads(stdout.read(length))
            with self._cv:
                if "id" in msg and ("result" in msg or "error" in msg):
                    self._responses[msg["id"]] = msg
                else:
                    self._notifications.append(msg)
                self._cv.notify_all()

    def request(self, method: str, params: dict | None = None, timeout: float = 15) -> dict:
        rid = next(self._ids)
        self._write({"jsonrpc": "2.0", "id": rid, "method": method, "params": params or {}})
        deadline = time.monotonic() + timeout
        with self._cv:
            while rid not in self._responses:
                remaining = deadline - time.monotonic()
                if remaining <= 0:
                    raise TimeoutError(f"no response for {method}")
                self._cv.wait(remaining)
            return self._responses.pop(rid)

    def notify(self, method: str, params: dict | None = None) -> None:
        self._write({"jsonrpc": "2.0", "method": method, "params": params or {}})

    def close(self) -> None:
        try:
            self._proc.stdin.close()
        except OSError:
            pass
        try:
            self._proc.wait(timeout=5)
        except subprocess.TimeoutExpired:
            self._proc.kill()


def _pos_of(source: str, needle: str) -> tuple[int, int]:
    idx = source.index(needle)
    before = source[:idx]
    return before.count("\n"), idx - (before.rfind("\n") + 1)


def main() -> None:
    workspace = pathlib.Path(sys.argv[1] if len(sys.argv) > 1 else "sample").resolve()
    sample = workspace / "main.demo"
    if not sample.exists():
        sys.exit(f"no sample file at {sample}")
    source = sample.read_text(encoding="utf-8")
    uri = sample.as_uri()

    client = LspClient([sys.executable, "-m", "demo_lsp"])
    try:
        init = client.request(
            "initialize",
            {"processId": None, "capabilities": {}, "rootUri": workspace.as_uri()},
        )
        caps = sorted(init["result"].get("capabilities", {}).keys())
        print(f"initialize ok; capabilities: {', '.join(caps)}")

        client.notify("initialized", {})
        client.notify(
            "textDocument/didOpen",
            {
                "textDocument": {
                    "uri": uri,
                    "languageId": "demo",
                    "version": 1,
                    "text": source,
                }
            },
        )

        symbols = client.request("textDocument/documentSymbol", {"textDocument": {"uri": uri}})
        print("documentSymbol:")
        for sym in symbols["result"]:
            rng = sym["range"]
            print(f"  {sym['name']:<12} {sym['kind']:<4} lines {rng['start']['line']}-{rng['end']['line']}")

        line, col = _pos_of(source, "greet")
        pos = {"line": line, "character": col + 2}

        hover = client.request(
            "textDocument/hover", {"textDocument": {"uri": uri}, "position": pos}
        )
        value = (hover["result"] or {}).get("contents", {}).get("value")
        print("hover:", (value or "<none>").splitlines()[0])

        definition = client.request(
            "textDocument/definition", {"textDocument": {"uri": uri}, "position": pos}
        )
        print(f"definition: {len(definition['result'])} location(s)")

        references = client.request(
            "textDocument/references",
            {"textDocument": {"uri": uri}, "position": pos, "context": {"includeDeclaration": True}},
        )
        print(f"references: {len(references['result'])} location(s)")

        ws_symbols = client.request("workspace/symbol", {"query": "gre"})
        print(f"workspace/symbol 'gre': {[s['name'] for s in ws_symbols['result']]}")

        client.request("shutdown", {})
        client.notify("exit", {})
        print("OK")
    finally:
        client.close()


if __name__ == "__main__":
    main()