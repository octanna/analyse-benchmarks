# Minecraft analytics plugin benchmark

Measures what analytics and stats plugins cost a Paper server with 200 simulated players: jar size, startup, tick time, CPU, memory and data sent. Every plugin runs on its own, on an identical server, next to a run with no plugin at all.

This benchmark is made by the team behind [Analyse](https://useanalyse.com), one of the plugins in it. Everything we used is here so you can check it or run it yourself.

## What is compared

| Target | Plugin | Version | Where the data goes |
|---|---|---|---|
| `baseline` | none | | |
| `analyse` | [Analyse](https://www.useanalyse.com/docs/installation) | see `versions.lock.json` | Hosted dashboard |
| `analysenet` | [analyse.net](https://games.analyse.net/downloads) | 2.0.0 | Hosted dashboard |
| `plan` | [Plan, Player Analytics](https://github.com/plan-player-analytics/Plan) | 5.9 build 3983 | Database and web server on your own server |
| `playerstats` | [PlayerStats](https://www.spigotmc.org/resources/playerstats.102347/) | 2.5 | Reads vanilla stats, shown in chat |
| `playtime` | [PlayTime](https://www.spigotmc.org/resources/44852/) | 3.4.1 | Files on your own server |

Analyse and analyse.net are different products from different companies, and are not affiliated.

Exact URLs and SHA-256 hashes are in `versions.lock.json`. The server is Paper 1.21.11 build 133 on Eclipse Temurin 25.

The Analyse download link always serves the newest version. When it has moved on from the pinned one, `fetch.sh` stops with a hash mismatch. Run `./scripts/pin-analyse.sh` to test the new version.

## How the hosted plugins are tested

Benchmark runs have no internet access. Analyse and analyse.net both send to a small local server (`mock-ingest/`) that accepts their data, waits 60 ms like an internet round trip, and logs the size of every request. No account, real key or real data is involved.

For analyse.net that means two changes to its default config: `endpoint` points at the local server, and `api-key` is a made-up key. The local server answers four calls:

| Call | Answer |
|---|---|
| `GET /v1/verify` | 200, key accepted, no experiments, 30 s heartbeat (the plugin's built-in default) |
| `POST /v1/ingest` | 200 |
| `GET /v1/notices` | 200, empty |
| `GET /v1/categories` | 200, empty |

We worked these out from what the plugin sends and accepts, not from the real service, whose answers may differ. Everything else is as shipped, including the TPS sample every 60 s and command name tracking.

Analyse has the same two changes, plus its update check turned off.

## Requirements

- Docker with at least 11 CPUs and 6 GB of free memory (tested on Linux x86-64 and with OrbStack on Apple silicon)
- `bash`, `curl`, `unzip`, `shasum` and `python3`
- Nothing else running in Docker. The matrix refuses to start otherwise, because it would skew the numbers.

No local JDK, Maven or Node is needed.

## Run it

```sh
./scripts/prepare.sh                        # once, needs internet
PROFILE=publish ./scripts/supervise.sh      # the benchmark, offline, about 3 hours
python3 -I scripts/analyze.py .work/publish/runs results/mine
python3 -I scripts/chart.py results/mine    # results/mine/report.html
```

| Profile | Players | Runs each | Warmup / measured | Starts | Time |
|---|---|---|---|---|---|
| `publish` | 200 | 5 | 90 s / 120 s | 6 | about 3 h |
| `quick` | 200 | 1 | 15 s / 30 s | 1 | about 20 min |
| `short` | 100, 200 | 2 | 30 s / 60 s | 1 | about 90 min |
| `full` | 20, 100, 200 | 3 | 90 s / 180 s | 5 | about 6 h |

All but `publish` also run Analyse with its API failing. Use `quick` to check that your setup works, not to compare plugins: one short run is mostly noise.

The order of plugins is shuffled within each repetition. Every load run is checked by `scripts/validate.py` as soon as it ends. A run the host disturbed (frozen VM, sleeping Mac) is moved to `invalid/` and redone once. An interrupted matrix picks up where it stopped when you run it again.

Smaller runs:

```sh
# one load run: target, players, repetition
./scripts/run-one.sh load plan 100 1
# five starts with no players (the first is a fresh install)
./scripts/run-one.sh startup plan 5
# part of the matrix
TARGETS="baseline plan" REPS=2 PROFILE=publish ./scripts/run-matrix.sh
# a plugin of your own: put it at .cache/plugins/myplugin.jar
TARGETS="baseline myplugin" PROFILE=publish ./scripts/run-matrix.sh
```

Settings (environment variables): `WARMUP_S`, `MEASURE_S`, `INGEST_DELAY_MS` (60), `SERVER_CPUS` (`0-3`), `BOT_CPUS` (`4-9`), `AUX_CPUS` (`10`), `SERVER_HEAP` (`3G`), `JFR=1` to record a Java Flight Recorder profile.

## Reading the results

The published results are in `results/publish-2026-12-23/`. They were measured on a rented Fly.io `performance-16x` machine (AMD EPYC, 16 dedicated CPUs, 32 GB of memory), with 4 of those CPUs given to the Minecraft server.

Expect tick time and CPU to vary a lot between runs. In the published run, the server with no plugin averaged anywhere from 12 to 20 ms per tick, so those columns do not rank the plugins.

`tables.md` gives the median of the runs with the lowest and highest in brackets. "Difference from no plugin" compares each run with the no-plugin run of the same repetition. It says "clear" only when every repetition agreed on the direction. Treat anything marked "noise" as no measurable difference.

## How a load run works

1. A fresh Docker volume gets a copy of the server template (Paper already
   started once, flat world, so every run starts from the same state), the
   probe, the plugin under test and its config.
2. The mock ingest starts (for every target, so each run has the same
   containers). It also acts as the RCON control host.
3. The server starts pinned to 4 CPU cores with a 3 GB heap and Aikar's flags.
4. Bots (`bots/`, mineflayer) join at 4 per second until the target count is
   online. Each bot walks a seeded random path, jumps, chats now and then,
   leaves after 2 to 8 minutes and comes back 5 to 20 seconds later (70% as
   the same player, 30% as a new one). Seed = repetition, so every plugin sees
   the same player behaviour in a given repetition.
5. 90 s warmup, then the measured window (120 s in the `publish` profile), then a forced full GC to read
   retained heap, then bots leave and the server stops.
6. Disk usage of each plugin folder is recorded after shutdown.

The probe (`probe/`) is a tiny plugin installed in every run, baseline
included, so its own cost cancels out. It records every tick's duration from
Paper's `ServerTickEndEvent`, plus per-second heap, allocation, process and
main-thread CPU, GC, and per-thread CPU and allocation at the start and end of
the window. It also times each plugin's `onEnable`.

## Server settings shared by every run

`configs/server/` and `scripts/prepare.sh`: offline mode (bots), flat world,
view distance 6, simulation distance 4, peaceful, no mob spawning, spawn
radius 400 so players spread out, the vanilla Locator Bar off, the per-IP join
throttle off, bStats off. The template step explains why for each.

## Files

```
bots/            headless players (mineflayer 4.39.1, lockfile included)
configs/server/  server.properties, bukkit.yml, bStats config
configs/targets/ per-plugin config (Analyse: endpoint points at the mock)
mock-ingest/     HTTPS stand-in for the ingest API + RCON client
probe/           measurement plugin
scripts/         prepare, build, fetch, run-one, run-matrix, analyze
results/         results (raw per-run CSV + tables)
versions.lock.json
```

`.cache/` (downloads, builds, template) and `.work/` (raw runs) are not
committed.

## License

The benchmark code is under the [MIT License](LICENSE). The plugins it downloads are not part of this repo and keep their own licenses.
