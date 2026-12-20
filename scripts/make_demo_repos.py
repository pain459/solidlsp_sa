# SPDX-License-Identifier: LicenseRef-MITNC-1.0

"""Generate N demo repositories (copies of the msl test repo) for fleet demos.

Usage:
    python scripts/make_demo_repos.py --count 50
    python scripts/make_demo_repos.py --count 50 --out deployments/demo/repos

The generated directory is gitignored; it exists purely to demo warm
pre-allocation ("launch a container with 50 repos -> 50 LSP processes").
"""

import argparse
import shutil
from pathlib import Path

_SRC = Path(__file__).parents[1] / "test" / "resources" / "repos" / "msl" / "test_repo"
_DEFAULT_OUT = Path(__file__).parents[1] / "deployments" / "demo" / "repos"


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--count", type=int, default=50, help="number of demo repos to generate")
    parser.add_argument("--out", type=Path, default=_DEFAULT_OUT, help="output directory (repos are created as out/repo-NN)")
    args = parser.parse_args()

    if not _SRC.is_dir():
        raise SystemExit(f"source repo not found: {_SRC}")

    created = 0
    for i in range(args.count):
        dest = args.out / f"repo-{i:02d}"
        if dest.exists():
            continue
        shutil.copytree(_SRC, dest)
        created += 1
    print(f"{created} new demo repo(s) in {args.out} ({args.count} total expected)")


if __name__ == "__main__":
    main()