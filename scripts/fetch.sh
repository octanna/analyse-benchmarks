#!/usr/bin/env bash
# Downloads Paper and the competitor plugins pinned in versions.lock.json and
# checks every SHA-256. Re-running skips files that already verify.
set -euo pipefail
source "$(dirname "$0")/lib.sh"

DL="$CACHE/downloads"
mkdir -p "$DL"

python3 - "$BENCH/versions.lock.json" <<'PY' | while read -r file url sha; do
import json, sys
lock = json.load(open(sys.argv[1]))
items = [lock["paper"]] + [p for p in lock["plugins"].values() if "url" in p]
for p in items:
    print(p["file"], p["url"], p["sha256"])
PY
  target="$DL/$file"
  if [[ -f "$target" ]] && [[ "$(shasum -a 256 "$target" | cut -d' ' -f1)" == "$sha" ]]; then
    log "ok      $file"
    continue
  fi
  log "fetch   $file"
  curl -fsSL -o "$target.part" "$url"
  got="$(shasum -a 256 "$target.part" | cut -d' ' -f1)"
  if [[ "$got" != "$sha" ]]; then
    rm -f "$target.part"
    echo "SHA-256 mismatch for $file: expected $sha, got $got" >&2
    [[ "$file" != analyse-paper-* ]] || echo "The Analyse link always serves the newest version. Run ./scripts/pin-analyse.sh to test that one instead." >&2
    exit 1
  fi
  mv "$target.part" "$target"
done
