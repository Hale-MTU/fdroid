"""Puts the Pages site together in _site/ (served at https://hale.ngo/fdroid/) and the state to record.

  _site/index.html            the landing page, from site/index.html
  _site/<path>/               each repository (repo, wear/repo, nightly/repo, nightly/wear/repo)
  _site/build.json            what this deployment holds
  build/published.json        the state the record job commits as state/published.json

fdroidserver's own index.html, index.png and index.css in a repository are a QR code for phones;
they are replaced by pages of our own. A phone repository's page has the add button, for the
phone that scanned the landing page's QR code and opened its address in a browser. A watch
repository's page, and every folder above a repository, sends the browser to the landing page.

The landing page has a QR code for each phone repository and never one for a watch repository:
a watch has no camera, so only a phone could scan it, and a watch repository added on a phone
would offer the OpenWatch watch app as an update to the phone app. Needs the qrcode package
(requirements.lock).
"""

from __future__ import annotations

import html
import json
import os
import shutil
import sys
from datetime import datetime, timezone
from pathlib import Path

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))  # python3 -I leaves the script folder out

import qrcode  # noqa: E402
from common import BUILD, ROOT, fail, load_config  # noqa: E402
from plan import fingerprint_of  # noqa: E402

SITE_URL = "https://hale.ngo/fdroid/"
LEFT_OUT = {"index.html", "index.png", "index.css", "status"}
MAX_BYTES = 300 * 1024 * 1024


def grouped(fingerprint: str) -> str:
    return " ".join(fingerprint[i:i + 4] for i in range(0, len(fingerprint), 4))


def apps_line(fetched: dict) -> str:
    items = fetched["included"]
    if not items:
        return "Nothing published here yet."
    newest: dict[str, dict] = {}
    for item in items:
        if item["app_id"] not in newest or item["code"] > newest[item["app_id"]]["code"]:
            newest[item["app_id"]] = item
    return ", ".join(f"{html.escape(i['name'])} {html.escape(i['version_name_found'])}" for i in newest.values())


def add_link(url: str, fingerprint: str) -> str:
    """The repository's address with its fingerprint, as fdroidserver's own QR code has it."""
    return f"{url}?fingerprint={fingerprint}"


def qr_svg(text: str, label: str) -> str:
    """An inline SVG QR code: black modules on white, so it scans in a dark theme too."""
    code = qrcode.QRCode(error_correction=qrcode.constants.ERROR_CORRECT_M, border=4)
    code.add_data(text)
    code.make(fit=True)
    matrix = code.get_matrix()
    size = len(matrix)
    runs = []
    for y, row in enumerate(matrix):
        x = 0
        while x < size:
            if row[x]:
                start = x
                while x < size and row[x]:
                    x += 1
                runs.append(f"M{start} {y}h{x - start}v1h-{x - start}z")
            else:
                x += 1
    return (f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {size} {size}" role="img" '
            f'aria-label="{html.escape(label)}" shape-rendering="crispEdges">'
            f'<rect width="{size}" height="{size}" fill="#fff"/><path fill="#000" d="{"".join(runs)}"/></svg>')


def pointer_page(name: str) -> str:
    template = (ROOT / "site" / "repo-index.html").read_text(encoding="utf-8")
    return template.replace("@TARGET@", f"{SITE_URL}#{name}")


def phone_repo_page(name: str, repo_conf: dict, repo_name: str, fingerprint: str) -> str:
    # Filled from fingerprints.json only: the page never shows a fingerprint from its own query
    # string, which anyone could put in a link.
    template = (ROOT / "site" / "repo-phone.html").read_text(encoding="utf-8")
    return (template.replace("@NAME@", html.escape(repo_name))
                    .replace("@ADDRESS@", repo_conf["url"])
                    .replace("@ADD_LINK@", "fdroidrepos://" + add_link(repo_conf["url"], fingerprint).removeprefix("https://"))
                    .replace("@FPG@", grouped(fingerprint))
                    .replace("@LANDING@", f"{SITE_URL}#{name}"))


def main() -> None:
    out = Path(sys.argv[1] if len(sys.argv) > 1 else ROOT / "_site")
    config = load_config()
    fetched = json.loads((BUILD / "fetched.json").read_text(encoding="utf-8"))
    fingerprints_file = Path(os.environ.get("FINGERPRINTS") or ROOT / "fingerprints.json")
    fingerprints = {k: v.upper() for k, v in json.loads(fingerprints_file.read_text(encoding="utf-8")).items()}

    shutil.rmtree(out, ignore_errors=True)
    out.mkdir(parents=True)
    page = (ROOT / "site" / "index.html").read_text(encoding="utf-8")
    for name, repo_conf in config["repos"].items():
        source = ROOT / "repos" / name / "repo"
        target = out / repo_conf["path"]
        shutil.copytree(source, target, ignore=lambda _d, names: [n for n in names if n in LEFT_OUT])
        key = name.upper().replace("-", "_")
        if repo_conf["form"] == "phone":
            repo_name = json.loads((source / "index-v2.json").read_text(encoding="utf-8"))["repo"]["name"]["en-US"]
            (target / "index.html").write_text(phone_repo_page(name, repo_conf, repo_name, fingerprints[name]), encoding="utf-8")
            label = f"QR code: add {repo_name} to F-Droid"
            page = page.replace(f"@QR_{key}@", qr_svg(add_link(repo_conf["url"], fingerprints[name]), label))
        else:
            if f"@QR_{key}@" in page:
                fail(f"site/index.html asks for a QR code of the watch repository {name}")
            (target / "index.html").write_text(pointer_page(name), encoding="utf-8")
        # The folders above a repository (wear/, nightly/, nightly/wear/) point at the landing page too.
        parent = target.parent
        while parent != out:
            if not (parent / "index.html").exists():
                (parent / "index.html").write_text(pointer_page(name), encoding="utf-8")
            parent = parent.parent
        page = (page.replace(f"@FP_{key}@", fingerprints[name])
                    .replace(f"@FPG_{key}@", grouped(fingerprints[name]))
                    .replace(f"@APPS_{key}@", apps_line(fetched[name])))
    updated = datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M UTC")
    page = page.replace("@UPDATED@", updated)
    if "@" in page and any(token in page for token in ("@FP_", "@FPG_", "@APPS_", "@QR_")):
        fail("site/index.html has a placeholder no repository filled")
    (out / "index.html").write_text(page, encoding="utf-8")

    selection = {name: entry["included"] + entry["skipped"] for name, entry in fetched.items()}
    published = fingerprint_of(selection)
    summary = {
        "updated": updated,
        "repos": {
            name: [{"file": i["file"], "code": i["code"], "sha256": i["sha256"], "tag": i["tag"]} for i in entry["included"]]
            for name, entry in fetched.items()
        },
    }
    (out / "build.json").write_text(json.dumps(summary, indent=2) + "\n", encoding="utf-8")
    (BUILD / "published.json").write_text(json.dumps(published, indent=2) + "\n", encoding="utf-8")

    total = 0
    for path in out.rglob("*"):
        if path.is_symlink():
            fail(f"symlink in the site: {path}")
        if path.suffix.lower() in {".p12", ".jks", ".keystore"}:
            fail(f"key file in the site: {path}")
        if path.is_file():
            total += path.stat().st_size
    if total > MAX_BYTES:
        fail(f"site is {total / 1048576:.0f} MB, over {MAX_BYTES / 1048576:.0f} MB")
    print(f"Site in {out}: {total / 1048576:.1f} MB")


if __name__ == "__main__":
    main()
