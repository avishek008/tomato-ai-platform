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

## Team distribution under concurrent streaming

On 27 December 2026 at commit `4869a43`, one local gateway worker handled four bursts in shared, spread, spread, shared order. Each burst used two serial warmups and 50 concurrent streaming requests, with a two-second mock pause after the first chunk, disabled cache and a 3+2 SQLAlchemy pool. Each shared burst used one team key. Spread bursts used one key per team across 50 teams.

| Duration in ms | Shared | Spread | Change |
| --- | ---: | ---: | ---: |
| Gateway excluding mock provider | 1,992.25 | 1,045.56 | −47.5% |
| First response body | 1,708.33 | 968.53 | −43.3% |
| Budget reservation | 1,343.76 | 654.51 | −51.3% |
| Budget settlement | 286.57 | 120.61 | −57.9% |
| Connection acquisition | 1,638.35 | 903.20 | −44.9% |
| Team locking SQL | 336.74 | 18.16 | −94.6% |
| SQL execution | 359.46 | 101.70 | −71.7% |
| Rate checks | 30.94 | 22.26 | −28.0% |

Each value averages two nearest-rank run p95s. Timers overlap. The paired differences in gateway p95 were −830.53 and −1,062.86 ms. Both comparisons favored spread traffic. The team locking query includes SQL execution and scheduling. Spreading traffic also changes key distribution. These results suggest contention on shared state but cannot isolate lock wait or establish a code optimization.

All 200 measured requests streamed successfully with 50 overlapping response bodies in each burst. All 208 requests including warmups matched traces, key attribution and settled balances. No holds remained for these teams. Cleanup revoked 50 keys and suspended 50 teams. **None of the four bursts met the gateway target below 50 ms p95.** Connection acquisition remained high even with independent teams.

## Connection ceiling under shared and distributed load

27 December 2026, commit `4869a43`. Each fresh gateway worker retained three connections. Overflow slots changed from two to seven, allowing at most five or ten connections. Every burst reached its configured ceiling and 50 overlapping SSE response bodies. The workload retained the two warmups and 50 measured requests. Each shared burst used a different team from the same synthetic cohort.

| Burst | Layout | Cap | Gateway p95 ms | Checkout p95 ms | Held p95 ms | Team locking SQL p95 ms |
| ---: | --- | ---: | ---: | ---: | ---: | ---: |
| 1 | shared | 5 | 1899.71 | 1692.39 | 250.96 | 175.88 |
| 2 | shared | 10 | 1881.12 | 1413.15 | 478.54 | 401.26 |
| 3 | spread | 5 | 860.18 | 771.52 | 157.95 | 21.18 |
| 4 | spread | 10 | 925.46 | 753.78 | 236.24 | 36.88 |
| 5 | spread | 10 | 943.15 | 749.09 | 246.63 | 38.03 |
| 6 | spread | 5 | 961.20 | 861.18 | 157.45 | 20.67 |
| 7 | shared | 10 | 2048.36 | 1475.97 | 550.61 | 378.01 |
| 8 | shared | 5 | 1533.56 | 1320.36 | 236.75 | 178.51 |

Mean of the two gateway p95s by condition, excluding measured mock provider time

| Layout | Five connections | Ten connections | Change | Paired changes, ten minus five |
| --- | ---: | ---: | ---: | --- |
| Shared | 1,716.64 ms | 1,964.74 ms | +14.5% | −18.60 ms, +514.80 ms |
| Spread | 910.69 ms | 934.30 ms | +2.6% | +65.28 ms, −18.06 ms |

**Retain the five-connection ceiling.** Each layout improved in one pair and regressed in the other. The larger pool reduced average checkout p95 by 4.1% and 8.0%, respectively, while cumulative connection holding time p95 rose 111.0% and 53.1%. The observed trade-off does not establish the cause of the waits. Further profiling should separate transaction lifetime, server-side waits and application scheduling before changing the budget path.

All 400 measured streams and 16 warmups matched trace IDs, key attribution and settled balances. No test holds remained. All 50 keys were revoked and 50 teams suspended. Zero of eight bursts met the gateway target below 50 ms p95. These local results do not predict hosted performance or clear earlier live reconciliation items.
