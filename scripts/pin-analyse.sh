#!/usr/bin/env bash
# The Analyse download link always serves the newest release, so it cannot be
# pinned by URL. This downloads the current one and records its version and
# SHA-256 in versions.lock.json. Pass a version to insist on it:
#
#   ./scripts/pin-analyse.sh 0.3.2
set -euo pipefail
source "$(dirname "$0")/lib.sh"
URL="https://useanalyse.com/api/download/paper"
mkdir -p "$CACHE/downloads"
tmp="$CACHE/downloads/.analyse-latest.jar"
curl -fsSL -o "$tmp" "$URL"
version="$(unzip -p "$tmp" paper-plugin.yml | sed -n 's/^version: *"\{0,1\}\([^"]*\)"\{0,1\} *$/\1/p')"
[[ -n "$version" ]] || { echo "could not read the plugin version" >&2; exit 1; }
if [[ -n "${1:-}" && "$1" != "$version" ]]; then
  rm -f "$tmp"; echo "the live download is $version, not $1" >&2; exit 1
fi
mv "$tmp" "$CACHE/downloads/analyse-paper-$version.jar"
sha="$(shasum -a 256 "$CACHE/downloads/analyse-paper-$version.jar" | cut -d' ' -f1)"
python3 -I - "$BENCH/versions.lock.json" "$version" "$sha" <<'PY'
import json, sys
path, version, sha = sys.argv[1:]
lock = json.load(open(path))
lock["plugins"]["analyse"].update(version=version, file=f"analyse-paper-{version}.jar", sha256=sha)
open(path, "w").write(json.dumps(lock, indent=2) + "\n")
PY
echo "pinned Analyse $version ($sha)"
