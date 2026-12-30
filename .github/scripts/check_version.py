"""Checks that every copy of the release version matches the repository's VERSION file.

VERSION holds the semantic version (MAJOR.MINOR.PATCH). The web app reads it from frontend/package.json (and its
lockfile) at build time, and the API image, whose build context is only backend/, carries it in tomchess/__init__.py.
With ``--tag REF`` (e.g. ``refs/tags/v0.3.0``) a release tag must also name exactly that version.
"""

from __future__ import annotations

import argparse
import json
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
SEMVER = re.compile(r"(0|[1-9]\d*)\.(0|[1-9]\d*)\.(0|[1-9]\d*)")


def copies(root: Path) -> dict[str, str | None]:
    package = json.loads((root / "frontend/package.json").read_text(encoding="utf-8"))
    lock = json.loads((root / "frontend/package-lock.json").read_text(encoding="utf-8"))
    init = (root / "backend/tomchess/__init__.py").read_text(encoding="utf-8")
    backend = re.search(r'^__version__ = "([^"]*)"\r?$', init, re.M)
    compose = (root / "compose.yaml").read_text(encoding="utf-8")
    images = dict(re.findall(r"image: ghcr\.io/tkubica12/tomchess-(api|web):(\S+)", compose))
    return {
        "frontend/package.json": package.get("version"),
        "frontend/package-lock.json": lock.get("version"),
        'frontend/package-lock.json packages[""]': lock.get("packages", {}).get("", {}).get("version"),
        "backend/tomchess/__init__.py": backend.group(1) if backend else None,
        "compose.yaml (api)": images.get("api"),
        "compose.yaml (web)": images.get("web"),
    }


def problems(root: Path, tag: str | None = None) -> list[str]:
    version = (root / "VERSION").read_text(encoding="utf-8").strip()
    found = []
    if not SEMVER.fullmatch(version):
        found.append(f"VERSION {version!r} is not MAJOR.MINOR.PATCH")
    for where, value in copies(root).items():
        if value != version:
            found.append(f"{where} has {value!r}, VERSION has {version!r}")
    if tag:
        name = tag.removeprefix("refs/tags/")
        if name != f"v{version}":
            found.append(f"tag {name!r} does not match VERSION {version!r} (expected 'v{version}')")
    return found


def main() -> int:
    parser = argparse.ArgumentParser(description="Check that all copies of the release version match VERSION.")
    parser.add_argument("--tag", help="release tag or ref to check against VERSION, e.g. refs/tags/v0.3.0")
    args = parser.parse_args()
    found = problems(ROOT, args.tag)
    for problem in found:
        print(f"::error::{problem}")
    if found:
        return 1
    print(f"Version {(ROOT / 'VERSION').read_text(encoding='utf-8').strip()} is consistent.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
