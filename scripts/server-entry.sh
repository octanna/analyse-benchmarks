#!/usr/bin/env bash
# Runs inside the server container.
#   /template  read-only server template (Paper started once, no plugins)
#   /jars      read-only: bench-probe.jar plus the plugin under test (if any)
#   /target    read-only: per-plugin config overrides
#   /libs      read-only: cached runtime libraries (only $LIB_DIR is copied)
#   /data      a Docker volume (Linux filesystem) the server runs in
#   /out       host folder for logs, probe output and disk footprint
set -euo pipefail

if [[ ! -f /data/.initialised ]]; then
  cp -a /template/. /data/
  rm -f /data/world/session.lock /data/.ready
  mkdir -p /data/plugins
  cp /jars/*.jar /data/plugins/
  if [[ -d /target/plugins ]]; then cp -R /target/plugins/. /data/plugins/; fi
  # Libraries the plugin would otherwise download on first start (see prepare.sh).
  if [[ -n "${LIB_DIR:-}" && -d "/libs/$LIB_DIR" ]]; then
    mkdir -p "/data/plugins/$LIB_DIR" && cp -R "/libs/$LIB_DIR/." "/data/plugins/$LIB_DIR/"
  fi
  touch /data/.initialised
fi

cd /data
rm -rf /data/plugins/BenchProbe/out
mkdir -p /out

JVM_FLAGS=(
  -Xms"${SERVER_HEAP}" -Xmx"${SERVER_HEAP}"
  # Aikar's flags (the common hosting default), minus DisableExplicitGC so the
  # probe can force a full GC when measuring retained heap.
  -XX:+UseG1GC -XX:+ParallelRefProcEnabled -XX:MaxGCPauseMillis=200
  -XX:+UnlockExperimentalVMOptions -XX:+AlwaysPreTouch
  -XX:G1NewSizePercent=30 -XX:G1MaxNewSizePercent=40 -XX:G1HeapRegionSize=8M
  -XX:G1ReservePercent=20 -XX:G1HeapWastePercent=5 -XX:G1MixedGCCountTarget=4
  -XX:InitiatingHeapOccupancyPercent=15 -XX:G1MixedGCLiveThresholdPercent=90
  -XX:G1RSetUpdatingPauseTimePercent=5 -XX:SurvivorRatio=32
  -XX:+PerfDisableSharedMem -XX:MaxTenuringThreshold=1
  -Djavax.net.ssl.trustStore=/certs/truststore.jks -Djavax.net.ssl.trustStorePassword=changeit
)

# Optional Java Flight Recorder profile for diagnosis (JFR=1). Off for measured runs.
if [[ "${JFR:-0}" == 1 ]]; then
  JVM_FLAGS+=(-XX:StartFlightRecording=filename=/out/${RUN_TAG:-run}.jfr,settings=profile,dumponexit=true)
fi

START_MS=$(date +%s%3N)
echo "container_start_ms	$START_MS" > /out/timing.tsv
set +e
java "${JVM_FLAGS[@]}" -jar paper.jar --nogui < /dev/null
CODE=$?
set -e
echo "java_exit_ms	$(date +%s%3N)" >> /out/timing.tsv
echo "java_exit_code	$CODE" >> /out/timing.tsv

# Collect results.
RUN_TAG="${RUN_TAG:-run}"
mkdir -p "/out/$RUN_TAG"
cp logs/latest.log "/out/$RUN_TAG/latest.log" 2>/dev/null || true
cp -R plugins/BenchProbe/out/. "/out/$RUN_TAG/" 2>/dev/null || true
{
  echo -e "path\tbytes\tfiles"
  for d in plugins/*/ world world/playerdata world/stats; do
    [[ -d "$d" ]] || continue
    [[ "$d" == plugins/BenchProbe/ ]] && continue
    echo -e "${d%/}\t$(du -sb "$d" | cut -f1)\t$(find "$d" -type f | wc -l)"
  done
} > "/out/$RUN_TAG/footprint.tsv"
find plugins -maxdepth 3 -type f ! -path 'plugins/BenchProbe/*' ! -name '*.jar' -printf '%s\t%p\n' \
  | sort -k2 > "/out/$RUN_TAG/plugin-files.tsv" || true
exit $CODE
