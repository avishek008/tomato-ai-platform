## Streaming load test

Commit `66f8e53`, 26 December 2026. One local Uvicorn worker, Python 3.12.3, four logical CPUs, 3.7 GiB RAM, local PostgreSQL and Redis. One synthetic team and one API key shared by 50 simultaneous clients. The cache was disabled. Two serial warmup calls preceded one measured burst.

**50 of 50 streams completed. Peak overlapping SSE response bodies reached 50. Gateway p95 was 1,883.14 ms, missing the target of less than 50 ms.** All 52 requests including warmups matched traces and settlements, with no remaining holds.

| Measurement | p50 (ms) | p95 (ms) | Maximum (ms) |
|---|---:|---:|---:|
| HTTP client total | 3,462.02 | 4,126.33 | 4,193.72 |
| ASGI server total | 3,339.00 | 4,041.33 | 4,098.36 |
| Mock provider | 2,158.61 | 2,180.54 | 2,201.57 |
| Gateway excluding mock provider | 1,180.80 | 1,883.14 | 1,944.93 |

For each request the benchmark measured elapsed time from ASGI entry through the final response body send, then subtracted time spent creating and advancing that request's mock iterator. The mock waited two seconds after the first chunk to exercise overlapping open streams. The subtraction includes event-loop scheduling delays during provider waits. Nearest-rank percentiles were calculated on individual differences. The measured interval excludes connection setup, work before ASGI entry, client delivery and cleanup after the last body send.

The load generator and server shared a laptop. This single burst tests one heavily used team. It does not measure the capacity of the hosted service or establish the cause of the slowdown.

### Contention experiment

Three subsequent local runs instrumented database checkout, SQL, authentication, rate limiting and budget transactions. The middle run queued reservation and settlement by team in the gateway process before those operations requested a database connection. All three runs reached 50 overlapping SSE bodies. Each reconciled all 52 traces and settlements, including warmups, with no outstanding holds.

| p95 in ms | Baseline A | Per-team queue | Baseline B |
|---|---:|---:|---:|
| Gateway excluding provider | 1692.37 | 1926.77 | 1642.54 |
| Before provider invocation | 1569.38 | 1759.47 | 1455.07 |
| Database checkout including connection and ping | 1454.34 | 178.15 | 1425.71 |
| Budget reservation | 1192.26 | 1581.88 | 792.93 |
| Team row locking SQL | 173.30 | 30.70 | 207.65 |
| Local queue wait | — | 1645.44 | — |
| Budget settlement | 152.39 | 173.61 | 183.62 |

These timings overlap. Reservation time includes connection acquisition, lock-related work and any local queue wait. SQL times include scheduling and execution. The measurements do not isolate PostgreSQL lock wait alone. With one team, all clients competed to update the same budget. Moving the wait into an application queue lowered checkout latency but raised gateway p95 by 13.9% versus the first control and 17.3% versus the second. The queue was discarded. No budget protections were removed.

### Connection pool experiment

All six runs used the same five-connection maximum. Each configuration ran twice in reverse order for the second round. Each run started a fresh gateway process. The fixed configuration could retain all five connections. The warm configuration also opened all five before the measured burst.

| Configuration | Gateway p95, run 1 / run 2 (ms) | Mean of run p95s (ms) | Opens per burst | Closes per burst |
|---|---:|---:|---:|---:|
| Default, 3 retained + 2 overflow | 1660.47 / 1589.95 | 1625.21 | 5 | 4 |
| Fixed, 5 retained | 1518.47 / 1571.88 | 1545.18 | 3 | 0 |
| Warm, 5 retained | 1617.86 / 1405.60 | 1511.73 | 0 | 0 |

All 300 measured streams completed and all 312 traces and settlements matched including warmups. No holds remained. Every run reached 50 overlapping SSE bodies. The fixed and warm mean p95s were 4.9% and 7.0% below the baseline mean respectively. These are means of two run percentiles, not pooled percentiles.

The warm pool eliminated new connections during measurement, yet cumulative checkout p95 per request remained 1413.12 and 1197.76 ms. Establishing new connections cannot explain all the delay. The measurements include pool waits and connection health checks. They do not establish how much of this time was caused by competing updates to the same team's budget. There is insufficient evidence to change the deployed pool. A next experiment would compare one shared team with independent teams at the same concurrency and inspect transaction duration and database lock waits.

### Reproduce the original burst

From the checkout root with the development database, Redis and virtual environment prepared, run `.venv/bin/python -B scripts/bench1819.py`. The benchmark starts temporary loopback processes and uses mock inference. It creates synthetic development records and attempts to revoke the test key and suspend the team during cleanup. The command reproduces the original burst. The later diagnostic runs used additional timing probes.
