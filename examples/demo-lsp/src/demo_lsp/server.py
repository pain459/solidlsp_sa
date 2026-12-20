# SPDX-License-Identifier: LicenseRef-MITNC-1.0
"""demo-lsp: a minimal language server built from scratch.

Modeled on serena's mSL server (src/solidlsp/language_servers/msl_lsp_server.py):
pygls + lsprotocol, stdio transport, stateless regex-based parsing.

pygls 2.x maintains the workspace's text documents automatically
(textDocument/didOpen -> workspace.put_text_document, and likewise for
change/close), so handlers can always read the latest buffer via
``server.workspace.get_text_document(uri)``.

Every feature handler is wrapped in try/except and returns an empty
result on error: one raising handler must never crash the session.
"""

import logging
import os
import pathlib
import re

from lsprotocol import types as lsp
from pygls.lsp.server import LanguageServer
from pygls.uris import to_fs_path

from .parser import line_col, parse_symbols, symbol_name_at

logger = logging.getLogger(__name__)

server = LanguageServer("demo-lsp", "0.1.0")

FILE_EXTENSION = ".demo"


def _path_to_uri(path: str) -> str:
    return pathlib.Path(path).as_uri()


def _get_workspace_roots() -> list[str]:
    """Workspace root paths: workspace folders if the client sent any, else root_path."""
    roots: list[str] = []
    try:
        ws = server.workspace
    except (RuntimeError, AttributeError):
        return roots

    if hasattr(ws, "folders") and ws.folders:
        for folder_uri in ws.folders:
            fs_path = to_fs_path(folder_uri)
            if fs_path:
                # resolve() normalizes drive letter casing on Windows
                fs_path = str(pathlib.Path(fs_path).resolve())
                if os.path.isdir(fs_path):
                    roots.append(fs_path)

    if not roots and hasattr(ws, "root_path") and ws.root_path:
        root = str(pathlib.Path(ws.root_path).resolve())
        if os.path.isdir(root):
            roots.append(root)

    return roots


def _get_all_files() -> list[tuple[str, str, str]]:
    """(uri, path, source) for every language file in the workspace.

    Open documents (possibly unsaved buffers) take precedence over disk
    reads; results are deduplicated by normalized filesystem path.
    """
    results: list[tuple[str, str, str]] = []
    seen_paths: set[str] = set()

    try:
        for uri, doc in server.workspace.text_documents.items():
            if uri.endswith(FILE_EXTENSION):
                file_path = to_fs_path(uri) or uri
                seen_paths.add(os.path.normcase(os.path.normpath(file_path)))
                results.append((uri, file_path, doc.source))
    except (RuntimeError, AttributeError):
        pass

    for root in _get_workspace_roots():
        for dirpath, _dirnames, filenames in os.walk(root):
            for fname in filenames:
                if not fname.endswith(FILE_EXTENSION):
                    continue
                full_path = os.path.join(dirpath, fname)
                norm = os.path.normcase(os.path.normpath(full_path))
                if norm in seen_paths:
                    continue
                seen_paths.add(norm)
                try:
                    with open(full_path, encoding="utf-8", errors="replace") as f:
                        results.append((_path_to_uri(full_path), full_path, f.read()))
                except OSError:
                    pass

    return results


@server.feature(lsp.TEXT_DOCUMENT_DOCUMENT_SYMBOL)
def document_symbol(params: lsp.DocumentSymbolParams) -> list[lsp.DocumentSymbol]:
    """Return document symbols for the given document."""
    try:
        doc = server.workspace.get_text_document(params.text_document.uri)
        return parse_symbols(doc.source)
    except Exception as e:
        logger.error("Error in documentSymbol: %s", e)
        return []


@server.feature(lsp.TEXT_DOCUMENT_HOVER)
def hover(params: lsp.HoverParams) -> lsp.Hover | None:
    """Return hover information for the symbol at the given position."""
    try:
        doc = server.workspace.get_text_document(params.text_document.uri)
        name = symbol_name_at(doc.source, params.position.line, params.position.character)
        if not name:
            return None

        # search all files for the symbol definition to build hover content
        for _uri, _path, source in _get_all_files():
            for sym in parse_symbols(source):
                if sym.name == name:
                    lines = source.split("\n")
                    start = sym.range.start.line
                    end = min(sym.range.end.line, start + 5)
                    snippet = "\n".join(lines[start : end + 1])
                    return lsp.Hover(
                        contents=lsp.MarkupContent(
                            kind=lsp.MarkupKind.Markdown,
                            value=f"```demo\n{snippet}\n```\n\n**Kind**: {sym.detail}",
                        )
                    )

        # fallback: the symbol name itself
        return lsp.Hover(
            contents=lsp.MarkupContent(kind=lsp.MarkupKind.Markdown, value=f"**{name}**")
        )
    except Exception as e:
        logger.error("Error in hover: %s", e)
        return None


@server.feature(lsp.TEXT_DOCUMENT_DEFINITION)
def definition(params: lsp.DefinitionParams) -> list[lsp.Location]:
    """Go to definition of the symbol at the given position."""
    try:
        doc = server.workspace.get_text_document(params.text_document.uri)
        name = symbol_name_at(doc.source, params.position.line, params.position.character)
        if not name:
            return []

        results: list[lsp.Location] = []
        for uri, _path, source in _get_all_files():
            for sym in parse_symbols(source):
                if sym.name == name:
                    results.append(lsp.Location(uri=uri, range=sym.selection_range))
        return results
    except Exception as e:
        logger.error("Error in definition: %s", e)
        return []


@server.feature(lsp.TEXT_DOCUMENT_REFERENCES)
def references(params: lsp.ReferenceParams) -> list[lsp.Location]:
    """Find all references to the symbol at the given position across the workspace."""
    try:
        doc = server.workspace.get_text_document(params.text_document.uri)
        name = symbol_name_at(doc.source, params.position.line, params.position.character)
        if not name:
            return []

        pattern = re.compile(rf"(?<![\w]){re.escape(name)}(?![\w])")
        results: list[lsp.Location] = []
        for uri, _path, source in _get_all_files():
            for m in pattern.finditer(source):
                ref_line, ref_col = line_col(source, m.start())
                results.append(
                    lsp.Location(
                        uri=uri,
                        range=lsp.Range(
                            lsp.Position(ref_line, ref_col),
                            lsp.Position(ref_line, ref_col + len(m.group(0))),
                        ),
                    )
                )
        return results
    except Exception as e:
        logger.error("Error in references: %s", e)
        return []


@server.feature(lsp.WORKSPACE_SYMBOL)
def workspace_symbol(params: lsp.WorkspaceSymbolParams) -> list[lsp.SymbolInformation]:
    """Search for symbols across the workspace (case-insensitive substring match)."""
    try:
        query = params.query.lower()
        results: list[lsp.SymbolInformation] = []
        for uri, _path, source in _get_all_files():
            for sym in parse_symbols(source):
                if query in sym.name.lower():
                    results.append(
                        lsp.SymbolInformation(
                            name=sym.name,
                            kind=sym.kind,
                            location=lsp.Location(uri=uri, range=sym.range),
                            container_name=sym.detail,
                        )
                    )
        return results
    except Exception as e:
        logger.error("Error in workspace/symbol: %s", e)
        return []


def main() -> None:
    logging.basicConfig(level=logging.INFO)
    logger.info("demo-lsp starting (stdio)")
    server.start_io()


if __name__ == "__main__":
    main()