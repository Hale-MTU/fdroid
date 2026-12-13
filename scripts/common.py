"""Shared helpers for the scripts that build Hale's F-Droid repositories. Standard library only."""

from __future__ import annotations

import hashlib
import json
import os
import re
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
BUILD = ROOT / "build"
STATE = ROOT / "state" / "published.json"

# The files whose change must rebuild the repositories even when no app changed.
INPUT_GLOBS = (
    "apps.json",
    "fingerprints.json",
    "requirements.lock",
    "repos/*/config.yml",
    "metadata/**/*",
    "site/**/*",
    "scripts/**/*",
    "assets/**/*",
)


def load_config() -> dict:
    return json.loads((ROOT / "apps.json").read_text(encoding="utf-8"))


def enabled_apps(config: dict) -> list[dict]:
    return [app for app in config["apps"] if app.get("enabled")]


def gh_json(path: str) -> object:
    """A GitHub API GET through the gh CLI, which reads GH_TOKEN."""
    out = subprocess.run(["gh", "api", path], check=True, capture_output=True, text=True).stdout
    return json.loads(out)


def run(args: list[str], **kwargs) -> subprocess.CompletedProcess:
    return subprocess.run(args, check=True, text=True, **kwargs)


def sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1 << 20), b""):
            digest.update(chunk)
    return digest.hexdigest()


def inputs_hash() -> str:
    """One hash over every file that shapes the output, so a change to them forces a rebuild."""
    files: set[Path] = set()
    for pattern in INPUT_GLOBS:
        files.update(path for path in ROOT.glob(pattern) if path.is_file() and "__pycache__" not in path.parts)
    digest = hashlib.sha256()
    for path in sorted(files):
        digest.update(path.relative_to(ROOT).as_posix().encode())
        digest.update(b"\0")
        digest.update(sha256_file(path).encode())
        digest.update(b"\n")
    return digest.hexdigest()


STABLE_TAG = re.compile(r"^[vV](\d+)\.(\d+)\.(\d+)$")


def marker_code(body: str | None, marker: str) -> int | None:
    found = re.search(r"<!--\s*" + re.escape(marker) + r":\s*(\d+)\s*-->", body or "")
    return int(found.group(1)) if found else None


def warn(message: str) -> None:
    print(f"::warning::{message}", file=sys.stderr)


def fail(message: str) -> None:
    print(f"::error::{message}", file=sys.stderr)
    sys.exit(1)


def write_output(name: str, value: str) -> None:
    """A step output in Actions; printed locally."""
    target = os.environ.get("GITHUB_OUTPUT")
    if target:
        with open(target, "a", encoding="utf-8") as handle:
            if "\n" in value:
                handle.write(f"{name}<<__EOF__\n{value}\n__EOF__\n")
            else:
                handle.write(f"{name}={value}\n")
    else:
        print(f"{name}={value}")
