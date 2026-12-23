## Tick time under load

Median of runs, with the range across runs in brackets. MSPT is milliseconds per tick (lower is better, 50 is the limit for 20 TPS).

### 200 players

| Plugin | TPS | MSPT mean | MSPT p95 | MSPT p99 | Main thread CPU (cores) | Change in mean MSPT vs no plugin |
|---|---|---|---|---|---|---|
| No plugin | 20.19 (20.03 to 20.19) | 12.84 (12.17 to 20.15) | 18.16 (16.52 to 38.32) | 24.23 (21.64 to 59.45) | 0.485 (0.457 to 0.659) | - |
| Analyse | 20.19 (20.18 to 20.19) | 16.36 (12.72 to 19.40) | 27.44 (17.55 to 32.62) | 39.25 (24.07 to 53.55) | 0.562 (0.476 to 0.637) | +3.53 |
| analyse.net | 20.19 (20.03 to 20.19) | 13.26 (12.43 to 22.05) | 19.03 (16.83 to 37.26) | 25.45 (22.76 to 52.61) | 0.498 (0.464 to 0.701) | +0.43 |
| Plan | 20.19 (20.03 to 20.19) | 13.37 (12.21 to 19.76) | 18.24 (16.84 to 34.06) | 24.75 (22.86 to 53.86) | 0.500 (0.460 to 0.650) | +0.53 |
| PlayerStats | 20.19 (20.18 to 20.20) | 18.31 (12.89 to 21.87) | 27.88 (17.85 to 48.05) | 44.21 (23.50 to 69.79) | 0.610 (0.488 to 0.673) | +5.48 |
| PlayTime | 20.19 (20.13 to 20.19) | 14.11 (13.56 to 28.67) | 21.01 (18.83 to 55.73) | 30.78 (27.23 to 91.20) | 0.534 (0.510 to 0.825) | +1.27 |

## CPU and memory under load

### 200 players

| Plugin | Process CPU (cores) | Allocation (MB/s) | Heap after full GC (MB) | Plugin's own threads CPU (ms/s) | Plugin's own threads allocation (MB/s) |
|---|---|---|---|---|---|
| No plugin | 1.163 (1.087 to 1.527) | 70.6 (69.1 to 70.7) | 553.5 (552.9 to 556.9) | - | - |
| Analyse | 1.349 (1.175 to 1.524) | 71.7 (70.5 to 74.1) | 555.8 (553.9 to 557.4) | 1.81 (1.48 to 2.51) | 0.02 (0.02 to 0.02) |
| analyse.net | 1.217 (1.146 to 1.660) | 82.7 (72.7 to 85.7) | 559.7 (556.3 to 562.6) | 1.44 (1.19 to 1.99) | 0.06 (0.06 to 0.06) |
| Plan | 1.221 (1.142 to 1.539) | 72.7 (69.5 to 83.4) | 561.5 (557.0 to 566.3) | 4.14 (4.00 to 5.59) | 0.20 (0.19 to 0.20) |
| PlayerStats | 1.443 (1.183 to 1.579) | 72.7 (72.0 to 84.5) | 560.6 (558.0 to 561.5) | 0.37 (0.24 to 0.55) | 0.10 (0.04 to 0.15) |
| PlayTime | 1.302 (1.217 to 1.857) | 73.7 (72.7 to 81.7) | 557.1 (553.6 to 560.5) | 0.00 (0.00 to 0.00) | 0.00 (0.00 to 0.00) |

## Difference from no plugin, run by run

Each run minus the no-plugin run of the same repetition. Median, range, and whether every repetition agreed on the direction.

| Plugin | Players | Mean tick (ms) | Process CPU (cores) | Allocation (MB/s) | Heap after GC (MB) |
|---|---|---|---|---|---|
| Analyse | 200 | -0.11 (-2.72 to 6.59), noise | 0.012 (-0.160 to 0.388), noise | 1.3 (0.9 to 3.4), clear | 2.3 (-3.0 to 4.4), noise |
| analyse.net | 200 | 0.45 (-3.13 to 4.58), noise | 0.080 (-0.195 to 0.256), noise | 12.2 (2.0 to 15.4), clear | 6.2 (1.6 to 9.7), clear |
| Plan | 200 | -0.62 (-2.21 to 7.59), noise | -0.021 (-0.123 to 0.452), noise | 2.0 (-0.0 to 12.7), noise | 5.6 (0.1 to 13.4), clear |
| PlayerStats | 200 | 2.75 (-1.50 to 9.06), noise | 0.099 (-0.056 to 0.443), noise | 2.2 (1.3 to 15.4), clear | 4.9 (4.6 to 7.8), clear |
| PlayTime | 200 | 0.73 (-2.01 to 15.86), noise | 0.054 (-0.096 to 0.721), noise | 3.0 (2.0 to 11.4), clear | 3.8 (-3.2 to 6.6), noise |

## Startup

| Plugin | Jar size | Enable time, first install (ms) | Enable time, restart (ms) | Server start, restart (s) | Idle heap after full GC (MB) |
|---|---|---|---|---|---|
| No plugin | - | 0 | 0 (0 to 0) | 10.90 (9.48 to 12.87) | 219.9 (219.5 to 220.0) |
| Analyse | 0.09 MB | 30 | 40 (35 to 59) | 11.81 (11.39 to 12.67) | 221.1 (220.6 to 221.8) |
| analyse.net | 3.95 MB | 1052 | 885 (811 to 1120) | 12.84 (11.75 to 14.20) | 222.9 (222.3 to 223.1) |
| Plan | 18.90 MB | 1613 | 1908 (1884 to 1938) | 13.05 (12.52 to 13.41) | 225.5 (224.9 to 225.9) |
| PlayerStats | 1.42 MB | 382 | 463 (382 to 516) | 11.42 (10.33 to 12.98) | 224.3 (224.0 to 225.1) |
| PlayTime | 0.22 MB | 224 | 203 (186 to 287) | 13.71 (10.62 to 13.92) | 221.5 (221.4 to 222.4) |

## Disk and network

| Plugin | Players | Plugin data on disk after run | Files | Data sent off the server during the measured window | Requests per minute |
|---|---|---|---|---|---|
| Analyse | 200 | 0.5 KB | 2 | 0.43 KB/s | 29.7 |
| analyse.net | 200 | 10.6 KB | 2 | 0.76 KB/s | 10.6 |
| Plan | 200 | 13631.1 KB | 7 | none | - |
| PlayerStats | 200 | 149.2 KB | 3 | none | - |
| PlayTime | 200 | 90.7 KB | 12 | none | - |
