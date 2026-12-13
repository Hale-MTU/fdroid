#!/usr/bin/env bash
# Builds all four repositories and the site, the same way locally and in CI:
#   plan (selection only), fetch and check the APKs, fdroid update per repository,
#   check the indexes, assemble _site/.
# Needs on PATH: python3, gh (GH_TOKEN), git, fdroid, apksigner, aapt2, jar, keytool, jarsigner.
# Needs FDROID_KEYSTORE_BASE64 or FDROID_KEYSTORE, and FDROID_KEYSTORE_PASS.
set -euo pipefail
cd "$(dirname "$0")/.."

for tool in python3 gh git fdroid apksigner aapt2 jar keytool jarsigner; do
    command -v "$tool" >/dev/null || { echo "::error::$tool is not on PATH" >&2; exit 1; }
done
: "${FDROID_KEYSTORE_PASS:?FDROID_KEYSTORE_PASS is not set}"

cleanup=""
if [ -z "${FDROID_KEYSTORE:-}" ]; then
    : "${FDROID_KEYSTORE_BASE64:?neither FDROID_KEYSTORE nor FDROID_KEYSTORE_BASE64 is set}"
    FDROID_KEYSTORE="$(mktemp "${RUNNER_TEMP:-/tmp}/fdroid-repos.XXXXXX.p12")"
    cleanup="$FDROID_KEYSTORE"
    printf '%s' "$FDROID_KEYSTORE_BASE64" | base64 -d > "$FDROID_KEYSTORE"
    chmod 600 "$FDROID_KEYSTORE"
fi
export FDROID_KEYSTORE
trap '[ -n "$cleanup" ] && rm -f "$cleanup"' EXIT

python3 -I scripts/plan.py
python3 -I scripts/fetch.py

for repo in repos/*/; do
    echo "== fdroid update in $repo"
    chmod 600 "$repo/config.yml"
    (cd "$repo" && fdroid update --clean --use-date-from-apk)
done

python3 -I scripts/check_index.py
python3 -I scripts/assemble_site.py "${1:-_site}"
