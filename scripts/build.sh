#!/usr/bin/env bash
# Builds the measurement probe inside a pinned Maven container (no local JDK
# needed). The plugins under test are downloaded, not built: see fetch.sh.
set -euo pipefail
source "$(dirname "$0")/lib.sh"

mkdir -p "$CACHE/plugins"
docker volume create analyse-bench-m2 >/dev/null
docker run --rm \
  -v "$BENCH/probe:/src/probe:ro" \
  -v analyse-bench-m2:/root/.m2 \
  -v "$CACHE/plugins:/out" \
  "$MAVEN_IMAGE" bash -euc '
    cp -r /src/probe /build-probe
    mvn -q -B -f /build-probe/pom.xml package
    cp /build-probe/target/bench-probe.jar /out/bench-probe.jar
  '
