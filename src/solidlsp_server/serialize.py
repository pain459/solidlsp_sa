# SPDX-License-Identifier: LicenseRef-MITNC-1.0

"""Serialization helpers for solidlsp/lsprotocol result objects.

solidlsp returns a mix of plain dicts (TypedDict-based ``UnifiedSymbolInformation``,
``Location``), ``__slots__`` classes from lsprotocol (e.g. ``Hover``), and sensai
``ToStringMixin`` objects (e.g. ``SymbolBody``, whose ``__str__`` recurses and must
never be called blindly). Note that ``request_full_symbol_tree`` nodes carry a
``parent`` key, so symbol trees are cyclic object graphs - ``to_jsonable`` detects
cycles along the current path and emits ``"<cycle>"`` for them.
"""

import dataclasses
from typing import Any

from solidlsp.ls import SymbolBody

CYCLE_MARKER = "<cycle>"


def to_jsonable(obj: Any, _active: set[int] | None = None) -> Any:
    """Recursively convert solidlsp/lsprotocol results into JSON-safe values.

    Never invokes an object's own ``__str__``/``__repr__`` (ToStringMixin classes
    can recurse); unknown objects degrade to a type-name placeholder. Cyclic
    references (e.g. the ``parent`` links in symbol trees) serialize as
    ``"<cycle>"``.
    """
    if obj is None or isinstance(obj, (str, int, float, bool)):
        return obj
    if isinstance(obj, SymbolBody):
        # memory-efficient body reference; expose the extracted text only
        return {"text": obj.get_text()}

    if _active is None:
        _active = set()
    marker = id(obj)
    if marker in _active:  # cycle along the current path
        return CYCLE_MARKER
    _active.add(marker)
    try:
        if isinstance(obj, dict):
            return {str(k): to_jsonable(v, _active) for k, v in obj.items()}
        if isinstance(obj, (list, tuple)):
            return [to_jsonable(v, _active) for v in obj]

        slots = getattr(type(obj), "__slots__", ())
        if slots:
            out: dict[str, Any] = {}
            for name in slots:
                if name == "__weakref__":
                    continue
                if hasattr(obj, name):
                    out[name] = to_jsonable(getattr(obj, name), _active)
            return out

        if dataclasses.is_dataclass(obj) and not isinstance(obj, type):
            return {f.name: to_jsonable(getattr(obj, f.name), _active) for f in dataclasses.fields(obj)}

        public = {k: v for k, v in vars(obj).items() if not k.startswith("_")}
        if public:
            return {k: to_jsonable(v, _active) for k, v in public.items()}

        return f"<{type(obj).__name__}>"
    finally:
        _active.discard(marker)