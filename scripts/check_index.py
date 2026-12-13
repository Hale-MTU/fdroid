"""Checks every generated repository against what fetch.py put in, before anything is published.

Fails on any difference: the address, the package set, each version's code, name, checksum,
signer, date and features, a release channel (OpenWrist skips any version that has one), the
entry file, the v1 index, and the key that signed the index jars (the repository's own key,
from fingerprints.json, or the file named by FINGERPRINTS for a local dry run).
"""

from __future__ import annotations

import json
import os
import re
import subprocess
import sys
from datetime import datetime
from pathlib import Path

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))  # python3 -I leaves the script folder out

from common import BUILD, ROOT, load_config, sha256_file  # noqa: E402

WATCH_FEATURE = "android.hardware.type.watch"
problems: list[str] = []


def problem(repo: str, message: str) -> None:
    problems.append(f"{repo}: {message}")


def jar_signer_fingerprint(jar: Path) -> str | None:
    out = subprocess.run(["keytool", "-printcert", "-jarfile", str(jar)], capture_output=True, text=True).stdout
    found = re.search(r"SHA256:\s*([0-9A-Fa-f:]{95})", out)
    return found.group(1).replace(":", "").upper() if found else None


def check_repo(name: str, repo_conf: dict, fetched: dict, fingerprint: str) -> None:
    repo = ROOT / "repos" / name / "repo"
    index = json.loads((repo / "index-v2.json").read_text(encoding="utf-8"))
    if index["repo"].get("address") != repo_conf["url"]:
        problem(name, f"address {index['repo'].get('address')!r}, expected {repo_conf['url']}")
    if not index["repo"].get("icon"):
        problem(name, "no repository icon")

    included = fetched["included"]
    packages = index.get("packages", {})
    if set(packages) != {item["app_id"] for item in included}:
        problem(name, f"packages {sorted(packages)}, expected {sorted({i['app_id'] for i in included})}")

    for item in included:
        package = packages.get(item["app_id"], {})
        meta = package.get("metadata", {})
        if meta.get("preferredSigner") != item["signer"]:
            problem(name, f"{item['app_id']}: preferredSigner {meta.get('preferredSigner')}")
        if not meta.get("icon"):
            problem(name, f"{item['app_id']}: no icon")
        version = package.get("versions", {}).get(item["sha256"])
        if version is None:
            problem(name, f"{item['file']}: not in the index")
            continue
        manifest = version.get("manifest", {})
        if manifest.get("versionCode") != item["code"]:
            problem(name, f"{item['file']}: versionCode {manifest.get('versionCode')}, expected {item['code']}")
        if manifest.get("versionName") != item["version_name_found"]:
            problem(name, f"{item['file']}: versionName {manifest.get('versionName')}")
        if version.get("file", {}).get("name") != "/" + item["file"]:
            problem(name, f"{item['file']}: file name {version.get('file', {}).get('name')}")
        if (manifest.get("signer") or {}).get("sha256") != [item["signer"]]:
            problem(name, f"{item['file']}: signer {manifest.get('signer')}")
        if "releaseChannels" in version:
            problem(name, f"{item['file']}: releaseChannels {version['releaseChannels']} (OpenWrist would skip it)")
        expected_ms = int(datetime.fromisoformat(item["date"].replace("Z", "+00:00")).timestamp()) * 1000
        if abs(version.get("added", 0) - expected_ms) >= 1000:
            problem(name, f"{item['file']}: added {version.get('added')}, expected {expected_ms}")
        watch = {"name": WATCH_FEATURE} in (manifest.get("features") or [])
        if watch != (repo_conf["form"] == "wear"):
            problem(name, f"{item['file']}: watch feature {'present' if watch else 'missing'} in a {repo_conf['form']} repository")
        if not (repo / item["file"]).is_file():
            problem(name, f"{item['file']}: file missing")

    entry = json.loads((repo / "entry.json").read_text(encoding="utf-8"))
    pointer = entry.get("index", {})
    if pointer.get("name") != "/index-v2.json" or pointer.get("sha256") != sha256_file(repo / "index-v2.json"):
        problem(name, f"entry.json does not point at this index-v2.json ({pointer})")

    v1 = json.loads((repo / "index-v1.json").read_text(encoding="utf-8"))
    if v1.get("repo", {}).get("address") != repo_conf["url"]:
        problem(name, "index-v1 address differs")
    v1_codes = sorted(p["versionCode"] for items in v1.get("packages", {}).values() for p in items)
    if v1_codes != sorted(item["code"] for item in included):
        problem(name, f"index-v1 codes {v1_codes}")

    for jar in ("entry.jar", "index-v1.jar"):
        found = jar_signer_fingerprint(repo / jar)
        if found != fingerprint:
            problem(name, f"{jar} signed by {found}, expected this repository's key {fingerprint}")
    # index-v1.jar is signed with the old algorithms old clients need, which current jarsigner
    # treats as unsigned; the fingerprint above covers it. entry.jar uses current algorithms.
    verify = subprocess.run(["jarsigner", "-verify", str(repo / "entry.jar")], capture_output=True, text=True)
    if verify.returncode != 0 or "jar verified" not in verify.stdout or "unsigned" in verify.stdout:
        problem(name, "entry.jar: jarsigner -verify failed")


def main() -> None:
    config = load_config()
    fetched = json.loads((BUILD / "fetched.json").read_text(encoding="utf-8"))
    fingerprints_file = Path(os.environ.get("FINGERPRINTS") or ROOT / "fingerprints.json")
    fingerprints = json.loads(fingerprints_file.read_text(encoding="utf-8"))
    for name, repo_conf in config["repos"].items():
        check_repo(name, repo_conf, fetched[name], fingerprints[name].upper())
    for line in problems:
        print(f"::error::{line}", file=sys.stderr)
    if problems:
        sys.exit(1)
    print("All repositories check out.")


if __name__ == "__main__":
    main()
