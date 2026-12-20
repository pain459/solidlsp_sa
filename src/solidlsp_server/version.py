# SPDX-License-Identifier: LicenseRef-MITNC-1.0

"""Package version (kept in its own module to avoid import cycles)."""

from importlib.metadata import PackageNotFoundError, version

try:
    __version__ = version("solidlsp-sa")
except PackageNotFoundError:  # pragma: no cover - running from a source checkout
    __version__ = "0.2.0"