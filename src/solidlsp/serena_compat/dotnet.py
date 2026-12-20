# SPDX-License-Identifier: LicenseRef-MITNC-1.0

""".NET runtime detection for the C#/VB.NET/F# language-server wrappers.

Stand-in for ``serena.util.dotnet.DotNETUtil`` (GPL) with equivalent behavior
for the surface the wrappers use: ``DotNETUtil(required_version, allow_higher_version)``,
``is_required_version_available()`` and ``get_dotnet_path_or_raise()``.

Version comparison follows the upstream ``serena.util.version.Version`` semantics:
numeric components of the version string (suffixes like ``rc1`` ignored),
``is_at_least`` compares component-wise, ``is_equal`` compares the leading
components. Where upstream would index-error on a version with fewer components
than requested, missing components are treated as 0.

The upstream ``install_dotnet_with_script`` helper is unused upstream and
intentionally not carried over.
"""

import logging
import re
import shutil

from solidlsp.ls_exceptions import SolidLSPException
from solidlsp.util.subprocess_util import subprocess_run

log = logging.getLogger(__name__)


def _parse_version(version_string: str) -> list[int]:
    """Numeric components of a version string; suffixes like "rc1" or "-dev" are ignored."""
    components: list[int] = []
    for part in version_string.split("."):
        num_str = ""
        for ch in part:
            if ch.isdigit():
                num_str += ch
            else:
                break
        if num_str == "":
            break
        components.append(int(num_str))
    return components


def _is_at_least(installed: list[int], required: list[int]) -> bool:
    for i, desired in enumerate(required):
        actual = installed[i] if i < len(installed) else 0
        if actual < desired:
            return False
        if actual > desired:
            return True
    return True


def _is_equal_prefix(installed: list[int], required: list[int]) -> bool:
    return installed[: len(required)] == required


class DotNETUtil:
    """Locates a .NET runtime installation satisfying a version requirement."""

    def __init__(self, required_version: str, allow_higher_version: bool = True):
        """
        :param required_version: the required .NET runtime version as a string (e.g. "10.0" for .NET 10.0)
        :param allow_higher_version: whether to allow higher versions than the required version
        """
        self._system_dotnet = shutil.which("dotnet")
        self._required_version_str = required_version
        self._required_version = _parse_version(required_version)
        self._allow_higher_version = allow_higher_version
        self._installed_versions = self._determine_installed_versions()

    def _determine_installed_versions(self) -> list[list[int]]:
        if not self._system_dotnet:
            log.info("Found no `dotnet` on system PATH; assuming no installed .NET versions")
            return []
        try:
            result = subprocess_run([self._system_dotnet, "--list-runtimes"], capture_output=True, text=True, check=True)
            version_strings = re.findall(r"Microsoft.NETCore.App\s+([^\s]+)", result.stdout)
            log.info("Installed .NET runtime versions: %s", version_strings)
            return [_parse_version(v) for v in version_strings]
        except Exception:
            log.warning("Failed to run 'dotnet --list-runtimes' to check .NET version; assuming no installed .NET versions")
            return []

    def is_required_version_available(self) -> bool:
        """Check whether the required .NET runtime version is installed."""
        for installed in self._installed_versions:
            if self._allow_higher_version:
                if _is_at_least(installed, self._required_version):
                    log.info(
                        "Found installed .NET runtime version %s which satisfies requirement of %s or higher",
                        installed,
                        self._required_version_str,
                    )
                    return True
            else:
                if _is_equal_prefix(installed, self._required_version):
                    log.info(
                        "Found installed .NET runtime version %s which satisfies requirement of %s",
                        installed,
                        self._required_version_str,
                    )
                    return True
        return False

    def get_dotnet_path_or_raise(self) -> str:
        """Return the path to the dotnet executable if the required .NET runtime version is available,
        otherwise raise an exception."""
        if not self.is_required_version_available():
            raise SolidLSPException(
                f"Required .NET runtime version {self._required_version_str} not found "
                f"(installed versions: {self._installed_versions}). "
                "Please install the required .NET runtime version from https://dotnet.microsoft.com/en-us/download/dotnet "
                "and ensure that `dotnet` is on the system PATH."
            )
        assert self._system_dotnet is not None
        return self._system_dotnet