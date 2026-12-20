# SPDX-License-Identifier: LicenseRef-MITNC-1.0
"""Standalone test collection configuration for the solidlsp-sa package.

The upstream (oraios/serena) language-integration tests run behind a test harness
that lives in the serena package (its root ``test/conftest.py``: SerenaAgent,
Project, config layer). That harness is NOT part of this standalone package, so:

- top-level framework tests importing the harness (``test.conftest``) or
  ``serena`` are ignored at collection time;
- language subdirectories are ignored, except those listed in
  ``_STANDALONE_LANG_DIRS`` (their tests need only this package and its
  dependencies).

The ``language_server`` fixture below is a minimal re-implementation of the
harness fixture (which wraps ``start_default_ls_context``): it starts the
language server for the parametrized ``LanguageServerId`` against the test
repository under ``test/resources/repos/``, without any Serena machinery.

To run the full upstream suite, use this package from an environment that also
provides serena (see README.md).
"""

import os
import pathlib
import re
from collections.abc import Iterator

import pytest

from solidlsp import SolidLanguageServer
from solidlsp.ls_config import LanguageServerConfig, LanguageServerId
from solidlsp.settings import SolidLSPSettings

_here = pathlib.Path(__file__).parent
_tests_dir = _here / "solidlsp"
_resources_dir = _here / "resources"

# Language directories whose tests run with this package alone (pure-Python language server).
_STANDALONE_LANG_DIRS = {"msl"}

_harness_import = re.compile(r"^\s*(?:from|import)\s+(?:serena\b|test\.conftest\b)", re.MULTILINE)

collect_ignore: list[str] = []

# top-level framework tests that need the serena harness
for _test_file in sorted(_tests_dir.glob("test_*.py")):
    if _harness_import.search(_test_file.read_text(encoding="utf-8")):
        collect_ignore.append(f"solidlsp/{_test_file.name}")

# language integration directories (except standalone ones)
for _lang_dir in sorted(p for p in _tests_dir.iterdir() if p.is_dir()):
    if _lang_dir.name not in _STANDALONE_LANG_DIRS:
        collect_ignore.append(f"solidlsp/{_lang_dir.name}")


def _repo_path(ls_id: LanguageServerId) -> pathlib.Path:
    return _resources_dir / "repos" / ls_id.get_key() / "test_repo"


@pytest.fixture(scope="module")
def language_server(request: pytest.FixtureRequest) -> Iterator[SolidLanguageServer]:
    """Start the language server for the language provided via indirect parametrization.

    Minimal standalone equivalent of the upstream harness fixture. Example:

    ```
    @pytest.mark.parametrize("language_server", [LanguageServerId.MSL], indirect=True)
    def test_something(language_server: SolidLanguageServer) -> None:
        ...
    ```
    """
    if not hasattr(request, "param"):
        raise ValueError("Language parameter must be provided via pytest.mark.parametrize")
    ls_id: LanguageServerId = request.param
    repo_path = str(_repo_path(ls_id))
    config = LanguageServerConfig(
        ls_id=ls_id,
        ignored_paths=[],
        trace_lsp_communication=False,
        workspace_folders=["."],
        additional_workspace_folders=[],
    )
    ls = SolidLanguageServer.create(
        config,
        repo_path,
        solidlsp_settings=SolidLSPSettings(
            project_data_path=os.path.join(repo_path, ".serena"),
        ),
    )
    with ls.start_server_context():
        yield ls