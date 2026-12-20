# SPDX-License-Identifier: LicenseRef-MITNC-1.0
from lsprotocol import types as lsp

from demo_lsp.parser import parse_symbols, symbol_name_at

SAMPLE = """\
function greet(name) {
    return "hello " + name
}

let greeting = greet("world")
"""


def test_parse_symbols_finds_function_and_variable():
    kinds = {s.name: s.kind for s in parse_symbols(SAMPLE)}
    assert kinds["greet"] == lsp.SymbolKind.Function
    assert kinds["greeting"] == lsp.SymbolKind.Variable


def test_function_range_covers_block():
    greet = next(s for s in parse_symbols(SAMPLE) if s.name == "greet")
    assert greet.range.start.line == 0
    assert greet.range.end.line == 2
    # selection_range covers just the name on the definition line
    sel = greet.selection_range
    assert sel.start.line == 0 and sel.end.line == 0


def test_comment_brace_is_not_counted():
    source = "function f() { # }\n}\nlet x = 1\n"
    f = next(s for s in parse_symbols(source) if s.name == "f")
    assert f.range.end.line == 1


def test_symbol_name_at_definition():
    assert symbol_name_at(SAMPLE, 0, 12) == "greet"  # inside "greet" on the def line
    assert symbol_name_at(SAMPLE, 4, 6) == "greeting"  # inside "greeting"


def test_symbol_name_at_call_site():
    # line 4: let greeting = greet("world")
    # cursor on "greet" (not on the let name) resolves to the call-site word
    assert symbol_name_at(SAMPLE, 4, 20) == "greet"


def test_symbol_name_at_out_of_range_line():
    assert symbol_name_at(SAMPLE, 99, 0) is None