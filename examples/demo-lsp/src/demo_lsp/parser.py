# SPDX-License-Identifier: LicenseRef-MITNC-1.0
"""Parser for the demo language.

This is the ONLY module that knows the language's grammar. The server
depends on exactly two functions from here:

- ``parse_symbols(source)``       -> the document's symbols
- ``symbol_name_at(source, ...)`` -> the symbol defined/used at a position

To target your own language, replace the regexes below with a real
grammar (tree-sitter, a hand-written parser, ...) while keeping these
two signatures; everything else keeps working.

Demo language grammar (deliberately tiny):

    function <name>(<args>) { ... }   -> a Function symbol spanning the block
    let <name> = <expr>               -> a Variable symbol spanning the line
    # ...                             -> comment (runs to end of line)
"""

import re

from lsprotocol import types as lsp

FUNCTION_PATTERN = re.compile(
    r"^[ \t]*function\s+([A-Za-z_]\w*)\s*\(",
    re.MULTILINE,
)
LET_PATTERN = re.compile(
    r"^[ \t]*let\s+([A-Za-z_]\w*)\s*=",
    re.MULTILINE,
)


def line_col(text: str, pos: int) -> tuple[int, int]:
    """Convert a character offset into a (line, character) position."""
    lines = text[:pos].split("\n")
    return len(lines) - 1, len(lines[-1]) if lines else 0


def _find_block_end(text: str, brace_pos: int) -> int:
    """Index of the '}' matching the '{' at ``brace_pos``, or -1 if unbalanced."""
    depth = 0
    i = brace_pos
    while i < len(text):
        ch = text[i]
        if ch == "#":  # comment: skip to end of line
            while i < len(text) and text[i] != "\n":
                i += 1
            continue
        if ch == "{":
            depth += 1
        elif ch == "}":
            depth -= 1
            if depth == 0:
                return i
        i += 1
    return -1


def parse_symbols(text: str) -> list[lsp.DocumentSymbol]:
    """Parse demo source and return its symbols, sorted by position."""
    symbols: list[lsp.DocumentSymbol] = []

    for m in FUNCTION_PATTERN.finditer(text):
        name = m.group(1)
        start_line, start_col = line_col(text, m.start())
        brace = text.find("{", m.end())
        if brace != -1:
            end = _find_block_end(text, brace)
            end_line, end_col = line_col(text, end if end != -1 else len(text) - 1)
        else:
            end_line, end_col = start_line, start_col + len(m.group(0))
        symbols.append(
            lsp.DocumentSymbol(
                name=name,
                kind=lsp.SymbolKind.Function,
                range=lsp.Range(lsp.Position(start_line, 0), lsp.Position(end_line, end_col + 1)),
                selection_range=lsp.Range(
                    lsp.Position(start_line, start_col),
                    lsp.Position(start_line, start_col + len(name)),
                ),
                detail="function",
            )
        )

    for m in LET_PATTERN.finditer(text):
        name = m.group(1)
        start_line, start_col = line_col(text, m.start())
        eol = text.find("\n", m.end())
        end_line, end_col = line_col(text, eol if eol != -1 else len(text) - 1)
        symbols.append(
            lsp.DocumentSymbol(
                name=name,
                kind=lsp.SymbolKind.Variable,
                range=lsp.Range(lsp.Position(start_line, 0), lsp.Position(end_line, end_col + 1)),
                selection_range=lsp.Range(
                    lsp.Position(start_line, start_col),
                    lsp.Position(start_line, start_col + len(name)),
                ),
                detail="variable",
            )
        )

    symbols.sort(key=lambda s: (s.range.start.line, s.range.start.character))
    return symbols


def symbol_name_at(text: str, line: int, character: int) -> str | None:
    """The symbol defined at the given position, else the identifier word under the cursor.

    Definition names take precedence when the cursor sits on them;
    otherwise the word at the cursor is returned (call sites).
    """
    lines = text.split("\n")
    if line >= len(lines):
        return None
    line_text = lines[line]

    for pattern in (FUNCTION_PATTERN, LET_PATTERN):
        for m in pattern.finditer(text):
            start_line, start_col = line_col(text, m.start())
            name = m.group(1)
            if start_line == line and start_col <= character <= start_col + len(name):
                return name

    # fallback: identifier word under the cursor (call sites, etc.)
    start = character
    while start > 0 and (line_text[start - 1].isalnum() or line_text[start - 1] == "_"):
        start -= 1
    end = character
    while end < len(line_text) and (line_text[end].isalnum() or line_text[end] == "_"):
        end += 1
    return line_text[start:end] or None