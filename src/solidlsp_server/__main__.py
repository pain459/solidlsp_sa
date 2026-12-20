# SPDX-License-Identifier: LicenseRef-MITNC-1.0

"""Module entrypoint: ``python -m solidlsp_server``."""

from .api import run_server

if __name__ == "__main__":
    run_server()