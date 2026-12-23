#!/usr/bin/env bash
# Runs run-matrix.sh until it finishes, surviving a sleeping Mac or a Docker
# restart: when the matrix stops because Docker went away (exit 3), wait for
# Docker to come back (starting OrbStack if it is installed) and resume.
# Runs the host froze are caught by validate.py inside run-matrix.sh.
#
#   PROFILE=quick nohup caffeinate -i ./scripts/supervise.sh > .work/quick.out 2>&1 &
set -uo pipefail
source "$(dirname "$0")/lib.sh"

for attempt in $(seq 1 20); do
  "$BENCH/scripts/run-matrix.sh"
  code=$?
  [[ $code -eq 3 ]] || exit $code
  log "Docker is gone (resume $attempt). Waiting for it to come back."
  for _ in $(seq 1 720); do
    docker info >/dev/null 2>&1 && break
    command -v orbctl >/dev/null && orbctl start >/dev/null 2>&1
    sleep 10
  done
  docker rm -f ${BENCH_TAG}-bots ${BENCH_TAG}-server ${BENCH_TAG}-ingest >/dev/null 2>&1 || true
done
log "gave up after 20 resumes"
exit 3
