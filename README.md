# Hale apps for F-Droid

F-Droid repositories with Hale's apps, served at **https://hale.ngo/fdroid/**. Each holds the
same signed APKs as the apps' GitHub releases, picked up within an hour of a release.

| Repository | Address | For |
|---|---|---|
| Hale apps | `https://hale.ngo/fdroid/repo` | phones: OpenVitals, OpenWatch and OpenBridge, the newest 3 releases each |
| Hale apps for watches | `https://hale.ngo/fdroid/wear/repo` | Wear OS watches: the OpenWatch watch app, the newest 3 releases |
| Hale apps (nightly) | `https://hale.ngo/fdroid/nightly/repo` | phones: the nightly builds |
| Hale apps for watches (nightly) | `https://hale.ngo/fdroid/nightly/wear/repo` | Wear OS watches: the nightly watch app |

The fingerprints are in [`fingerprints.json`](fingerprints.json) and on the landing page, which
also has a QR code for each phone repository (its address with the fingerprint, as fdroidserver
writes it). Add a watch repository only on a watch (in OpenWrist): the OpenWatch watch app shares
its package with the phone app and has the higher version code, so a phone store that ignores the
watch feature would replace the phone app with it. That is why a watch repository has no QR code:
a watch has no camera, so only a phone could scan it.

Each phone repository's own folder (`/fdroid/repo/`) has a page with the add button, for a phone
whose camera opened the QR code's address in the browser. It shows the fingerprint from
`fingerprints.json`, never one from the address it was opened with. A watch repository's folder
sends the browser to the landing page.

## How it works

`.github/workflows/publish.yml` runs every hour, on a push and by hand:

1. **plan** (`scripts/plan.py`) reads the apps' releases through the GitHub API, picks what each
   repository holds (`apps.json`) and compares it with `state/published.json`. Nothing changed:
   the run ends.
2. **build** (`scripts/build.sh`, in the `fdroid-signing` environment, which holds the key)
   downloads each APK and checks it before fdroidserver reads it (`scripts/fetch.py`): the
   checksum against the release's `.sha256` file and GitHub's digest, the only signer against the
   pin in `apps.json`, the package and version code against the release's version marker, and the
   watch feature (a watch repository takes only APKs that declare it, a phone repository only APKs
   that do not). A failure stops the run for a release; a broken nightly is left out with a
   warning. Then `fdroid update` per repository, `scripts/check_index.py` over every index (no
   release channel, which OpenWrist skips; dates, signers, features, the key that signed the
   index), and `scripts/assemble_site.py`.
3. **deploy** publishes the site to GitHub Pages; **record** commits `state/published.json`.

Dates in the index are the release dates (the APK's mtime, `--use-date-from-apk`), so a rebuild
changes nothing but the index timestamp. The metadata in `metadata/` never sets `CurrentVersion`
or `CurrentVersionCode`: fdroidserver would mark every newer version Beta. Phone apps take their
names, descriptions and graphics from their own `fastlane/` folder at the release tag; the watch
app's texts are in `metadata/wear/`.

## Adding an app

An entry in `apps.json` (its asset names, the `<Name>-Version-Code` marker its release notes end
with, the SHA-256 of its signing certificate from `apksigner verify --print-certs`) and a
`metadata/<form>/<package>.yml`. Files an app's fastlane folder lacks can sit in
`metadata/<form>/<package>/<locale>/`, laid out like fastlane; the app's own files win. OpenBridge's
icon is there, since its releases up to 0.2.0 carry none, and `check_index.py` fails an app without
one.

## The signing keys

One PKCS12 keystore holds four keys, one per repository (`hale-apps`, `hale-apps-wear`,
`hale-apps-nightly`, `hale-apps-nightly-wear`). Each repository needs its own: F-Droid clients
treat two addresses signed by one key as mirrors of one repository. The keystore and its password
are the `FDROID_KEYSTORE_BASE64` and `FDROID_KEYSTORE_PASS` secrets of the `fdroid-signing`
environment, and are kept offline by the maintainer. Losing them means every user has to remove
and re-add the repositories; they never sign the apps, which keep their own keys.

## Running it locally

Needs Python 3.14, `gh` (logged in), git, Android build-tools (`apksigner`, `aapt2`) and a JDK
(`jar`, `keytool`, `jarsigner`) on `PATH`:

```sh
python3 -m venv .venv && .venv/bin/pip install --require-hashes --no-deps -r requirements.lock
export PATH="$PWD/.venv/bin:$PATH" FDROID_KEYSTORE=/path/to/keys.p12 FDROID_KEYSTORE_PASS=...
# With a throwaway keystore, point FINGERPRINTS at a file with its four fingerprints.
scripts/build.sh _site && python3 -m http.server -d _site
```

`requirements.lock` is `pip-compile --generate-hashes --allow-unsafe --strip-extras` of
`requirements.in` under Python 3.14.

## License

The scripts and pages of this repository are licensed under the [`GNU Affero General Public License v3.0 or later`](LICENSE). The apps it publishes keep their own licenses.
