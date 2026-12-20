# SPDX-License-Identifier: LicenseRef-MITNC-1.0

"""Path matching against pathspec patterns.

Stand-in for ``serena.util.file_system.match_path`` (GPL) with equivalent
behavior, so the MIT-only package does not depend on serena.
"""

import os

from pathspec import PathSpec


def match_path(relative_path: str, path_spec: PathSpec, root_path: str = "", is_dir: bool | None = None) -> bool:
    """Match a relative path against a pathspec, massaging the input so that both
    root-anchored patterns (``/src/...``) and directory patterns match reliably.

    :param relative_path: relative path to match against the pathspec
    :param path_spec: the pathspec to match against
    :param root_path: the root path from which the relative path is derived
        (used only to stat the path when ``is_dir`` is not given)
    :param is_dir: whether the path is a directory, where the caller already knows;
        passing it avoids an ``os.path.isdir`` call. ``None`` determines it from
        the filesystem.
    :return: True if the pathspec matches the path
    """
    if str(relative_path) in {"", "."}:
        return False

    normalized_path = str(relative_path).replace(os.path.sep, "/")

    # Patterns anchored at the repo root (e.g. /src/...) only match paths that
    # pathspec sees as root-relative; prefix the path with "/" so anchored and
    # unanchored patterns behave consistently.
    if not normalized_path.startswith("/"):
        normalized_path = "/" + normalized_path

    # pathspec only matches directories when the path ends with "/"
    # (see https://github.com/cpburnz/python-pathspec/issues/89). A path that
    # already ends with "/" needs no stat: the slash is only ever appended.
    if not normalized_path.endswith("/"):
        if is_dir is None:
            abs_path = os.path.abspath(os.path.join(root_path, relative_path))
            is_dir = os.path.isdir(abs_path)
        if is_dir:
            normalized_path += "/"

    return path_spec.match_file(normalized_path)