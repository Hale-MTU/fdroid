"""Picks what each repository should hold from the apps' GitHub releases, and says whether to build.

Writes build/selection.json. In Actions it also sets the step output `build` (true or false):
true on a push or a forced run, or when the selection or this repository's inputs differ from
what state/published.json says was deployed last.
"""

from __future__ import annotations

import json
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))  # python3 -I leaves the script folder out

from common import (  # noqa: E402
    BUILD,
    STABLE_TAG,
    STATE,
    enabled_apps,
    fail,
    gh_json,
    inputs_hash,
    load_config,
    marker_code,
    warn,
    write_output,
)


def asset_named(release: dict, name: str) -> dict | None:
    return next((asset for asset in release.get("assets", []) if asset["name"] == name), None)


def entry(app: dict, release: dict, asset: dict, code: int, channel: str) -> dict:
    digest = (asset.get("digest") or "").removeprefix("sha256:") or None
    return {
        "app_id": app["id"],
        "name": app["name"],
        "form": app["form"],
        "channel": channel,
        "source": app["source"],
        "tag": release["tag_name"],
        "asset": asset["name"],
        "digest": digest,
        "size": asset["size"],
        "code": code + app["code_offset"],
        "version_name": release["tag_name"][1:] if channel == "stable" else None,
        # A release keeps its publication date; the rolling nightly's asset is replaced each night.
        "date": release["published_at"] if channel == "stable" else asset["updated_at"],
        "signer": app["signer"],
    }


def stable_entries(app: dict, releases: list[dict], keep: int) -> list[dict]:
    candidates = []
    for release in releases:
        tag = release["tag_name"]
        if release.get("draft") or release.get("prerelease") or not STABLE_TAG.match(tag):
            continue
        name = app["release_asset"].format(tag=tag)
        asset = asset_named(release, name)
        code = marker_code(release.get("body"), app["marker"])
        if asset is None or asset_named(release, name + ".sha256") is None or code is None:
            warn(f"{app['source']} {tag}: no {name}, its .sha256 or the {app['marker']} marker; left out")
            continue
        candidates.append(entry(app, release, asset, code, "stable"))
    candidates.sort(key=lambda item: item["code"], reverse=True)
    kept = candidates[:keep]
    if candidates:
        newest = max(candidates, key=lambda item: tuple(int(part) for part in STABLE_TAG.match(item["tag"]).groups()))
        if newest not in kept:
            fail(f"{app['source']}: the newest release {newest['tag']} is not among the {keep} highest version codes")
    return kept


def nightly_entries(app: dict, releases: list[dict]) -> list[dict]:
    release = next((item for item in releases if item["tag_name"] == "nightly"), None)
    if release is None:
        return []
    asset = asset_named(release, app["nightly_asset"])
    code = marker_code(release.get("body"), app["marker"])
    if asset is None or asset_named(release, app["nightly_asset"] + ".sha256") is None or code is None:
        warn(f"{app['source']} nightly: no {app['nightly_asset']}, its .sha256 or the marker; left out")
        return []
    return [entry(app, release, asset, code, "nightly")]


def select(config: dict) -> dict:
    keep = int(config["keep_releases"])
    releases_by_source: dict[str, list[dict]] = {}
    selection: dict[str, list[dict]] = {name: [] for name in config["repos"]}
    for app in enabled_apps(config):
        if app["source"] not in releases_by_source:
            releases_by_source[app["source"]] = gh_json(f"repos/{app['source']}/releases?per_page=100")
        releases = releases_by_source[app["source"]]
        for name, repo in config["repos"].items():
            if repo["form"] != app["form"]:
                continue
            found = stable_entries(app, releases, keep) if repo["channel"] == "stable" else nightly_entries(app, releases)
            selection[name].extend(found)
    return selection


def fingerprint_of(selection: dict) -> dict:
    """What identifies a deployment: the APKs by checksum (or name and date) and this repository's inputs."""
    return {
        "inputs": inputs_hash(),
        "repos": {
            name: sorted(item["digest"] or f"{item['asset']}@{item['date']}" for item in items)
            for name, items in selection.items()
        },
    }


def main() -> None:
    config = load_config()
    selection = select(config)
    BUILD.mkdir(exist_ok=True)
    (BUILD / "selection.json").write_text(json.dumps(selection, indent=2) + "\n", encoding="utf-8")
    for name, items in selection.items():
        print(f"{name}: " + (", ".join(f"{item['name']} {item['tag']} ({item['code']})" for item in items) or "nothing"))

    current = fingerprint_of(selection)
    published = json.loads(STATE.read_text(encoding="utf-8")) if STATE.exists() else None
    event = os.environ.get("EVENT", "")
    force = os.environ.get("FORCE", "").lower() == "true"
    changed = published is None or {"inputs": published.get("inputs"), "repos": published.get("repos")} != current
    build = force or event == "push" or changed
    print(f"build={str(build).lower()} (event={event or 'local'}, force={force}, changed={changed})")
    write_output("build", str(build).lower())


if __name__ == "__main__":
    main()
