"""Downloads and checks every APK build/selection.json names, and lays out each repository's inputs.

For each repository in repos/<name>/ it writes, from scratch:
  repo/<apk>                 the checked APK, its mtime set to the release date
  icon.png                   the repository icon, which fdroid update copies into repo/icons/
  metadata/<id>.yml          from metadata/<form>/<id>.yml
  metadata/<id>/<locale>/    the app's fastlane texts and graphics (phone) or its icon (watch),
                             over metadata/<form>/<id>/ when that folder exists

A check that fails on a stable build stops the run. On a nightly build the app is left out of
that nightly repository with a warning, so a broken nightly never holds back a release.
Writes build/fetched.json: per repository, what went in and what was left out.

Needs gh, git, apksigner and aapt2 on PATH.
"""

from __future__ import annotations

import json
import os
import re
import shutil
import subprocess
import sys
from datetime import datetime
from pathlib import Path

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))  # python3 -I leaves the script folder out

from common import BUILD, ROOT, fail, load_config, run, sha256_file, warn  # noqa: E402

WATCH_FEATURE = "android.hardware.type.watch"
FASTLANE = "fastlane/metadata/android"
PHONE_FILES = ("title.txt", "short_description.txt", "full_description.txt")


class CheckFailed(Exception):
    pass


def download(item: dict, into: Path) -> Path:
    into.mkdir(parents=True, exist_ok=True)
    run(["gh", "release", "download", item["tag"], "-R", item["source"],
         "-p", item["asset"], "-p", item["asset"] + ".sha256", "-D", str(into), "--clobber"])
    return into / item["asset"]


def check_checksum(item: dict, apk: Path) -> str:
    actual = sha256_file(apk)
    listed = (apk.parent / (apk.name + ".sha256")).read_text(encoding="utf-8").split()
    if not listed or listed[0].lower() != actual:
        raise CheckFailed(f"{apk.name}: sha256 differs from its .sha256 file")
    if item["digest"] and item["digest"].lower() != actual:
        raise CheckFailed(f"{apk.name}: sha256 differs from GitHub's digest")
    return actual


def check_signer(item: dict, apk: Path) -> None:
    out = subprocess.run(["apksigner", "verify", "--print-certs", str(apk)], capture_output=True, text=True)
    if out.returncode != 0:
        raise CheckFailed(f"{apk.name}: apksigner verify failed: {out.stderr.strip()[:300]}")
    # Older apksigner prints "Signer #1 certificate …", newer "V2 Signer: certificate …" per scheme.
    digests = set(re.findall(
        r"^(?:Signer #\d+|V[\d.]+ Signer(?: #\d+)?):? certificate SHA-256 digest: ([0-9a-f]{64})$", out.stdout, re.M))
    if digests != {item["signer"]}:
        raise CheckFailed(f"{apk.name}: signed by {sorted(digests)}, expected only {item['signer']}")


def check_manifest(item: dict, apk: Path) -> None:
    out = run(["aapt2", "dump", "badging", str(apk)], capture_output=True).stdout
    package = re.search(r"^package: name='([^']+)' versionCode='(\d+)' versionName='([^']*)'", out, re.M)
    if not package:
        raise CheckFailed(f"{apk.name}: no package line in aapt2 badging")
    name, code, version_name = package.group(1), int(package.group(2)), package.group(3)
    if name != item["app_id"]:
        raise CheckFailed(f"{apk.name}: package {name}, expected {item['app_id']}")
    if code != item["code"]:
        raise CheckFailed(f"{apk.name}: versionCode {code}, expected {item['code']}")
    if item["version_name"] is not None and version_name != item["version_name"]:
        raise CheckFailed(f"{apk.name}: versionName {version_name}, expected {item['version_name']}")
    # Declared features sit indented under a feature-group; implied ones have their own prefix.
    watch = re.search(r"^\s*uses-feature: name='" + re.escape(WATCH_FEATURE) + "'$", out, re.M) is not None
    # The check that keeps a watch APK out of a phone repository, and the other way round.
    if watch != (item["form"] == "wear"):
        raise CheckFailed(f"{apk.name}: {'declares' if watch else 'lacks'} {WATCH_FEATURE}, wrong for a {item['form']} build")
    item["version_name_found"] = version_name


def fastlane_checkout(source: str, ref: str) -> Path:
    """The app's fastlane folder at a tag, by a shallow sparse clone."""
    target = BUILD / "src" / f"{source.replace('/', '_')}@{ref}"
    if not target.exists():
        run(["git", "-c", "advice.detachedHead=false", "clone", "-q", "--depth", "1", "--filter=blob:none",
             "--sparse", "--branch", ref, f"https://github.com/{source}.git", str(target)])
        run(["git", "-C", str(target), "sparse-checkout", "set", FASTLANE])
    return target / FASTLANE


def copy_metadata(repo_dir: Path, item: dict, ref: str) -> None:
    template = ROOT / "metadata" / item["form"] / f"{item['app_id']}.yml"
    shutil.copyfile(template, repo_dir / "metadata" / f"{item['app_id']}.yml")
    target = repo_dir / "metadata" / item["app_id"]
    # Fastlane-shaped files a release lacks (OpenBridge 0.2.0 has no store icon); the app's own win.
    fallback = ROOT / "metadata" / item["form"] / item["app_id"]
    if fallback.is_dir():
        shutil.copytree(fallback, target, dirs_exist_ok=True)
    fastlane = fastlane_checkout(item["source"], ref)
    for locale_dir in sorted(path for path in fastlane.iterdir() if path.is_dir()):
        locale = locale_dir.name
        if item["form"] == "wear":
            # The watch's texts live in its .yml; fastlane describes the phone app. Its icon is shared.
            icon = locale_dir / "images" / "icon.png"
            if locale == "en-US" and icon.exists():
                (target / locale / "images").mkdir(parents=True, exist_ok=True)
                shutil.copyfile(icon, target / locale / "images" / "icon.png")
            continue
        for name in PHONE_FILES:
            if (locale_dir / name).exists():
                (target / locale).mkdir(parents=True, exist_ok=True)
                shutil.copyfile(locale_dir / name, target / locale / name)
        images = locale_dir / "images"
        if images.is_dir():
            shutil.copytree(images, target / locale / "images", dirs_exist_ok=True)


def prepare_repo(name: str) -> Path:
    repo_dir = ROOT / "repos" / name
    for generated in ("repo", "metadata", "tmp", "archive", "stats", "unsigned"):
        shutil.rmtree(repo_dir / generated, ignore_errors=True)
    (repo_dir / "repo").mkdir()
    (repo_dir / "metadata").mkdir()
    # config.yml's repo_icon is read from the repository folder; fdroid update copies it into
    # repo/icons/ after clearing that folder, so it cannot be put there beforehand.
    shutil.copyfile(ROOT / "assets" / "repo-icon.png", repo_dir / "icon.png")
    return repo_dir


def main() -> None:
    config = load_config()
    selection = json.loads((BUILD / "selection.json").read_text(encoding="utf-8"))
    fetched: dict[str, dict] = {}
    for name, items in selection.items():
        repo_dir = prepare_repo(name)
        included, skipped = [], []
        for item in items:
            try:
                apk = download(item, BUILD / "dl" / name / item["tag"])
                item["sha256"] = check_checksum(item, apk)
                check_signer(item, apk)
                check_manifest(item, apk)
            except (CheckFailed, subprocess.CalledProcessError) as error:
                if item["channel"] == "stable":
                    fail(f"{name}: {error}")
                warn(f"{name}: {item['name']} nightly left out: {error}")
                skipped.append(item)
                continue
            # A nightly's name never changes; the code in it keeps a cached old file from passing for the new one.
            file_name = item["asset"] if item["channel"] == "stable" else f"{Path(item['asset']).stem}-{item['code']}.apk"
            placed = repo_dir / "repo" / file_name
            shutil.copyfile(apk, placed)
            placed.chmod(0o644)
            stamp = datetime.fromisoformat(item["date"].replace("Z", "+00:00")).timestamp()
            os.utime(placed, (stamp, stamp))
            item["file"] = file_name
            included.append(item)
        # One metadata set per app: from the newest release it holds, or the nightly tag.
        for app_id in dict.fromkeys(item["app_id"] for item in included):
            newest = max((item for item in included if item["app_id"] == app_id), key=lambda item: item["code"])
            copy_metadata(repo_dir, newest, newest["tag"])
        fetched[name] = {"included": included, "skipped": skipped}
        print(f"{name}: {len(included)} APK(s) in, {len(skipped)} left out")
    (BUILD / "fetched.json").write_text(json.dumps(fetched, indent=2) + "\n", encoding="utf-8")
    if not any(entry["included"] for entry in fetched.values()):
        fail("no APK passed the checks")


if __name__ == "__main__":
    main()
