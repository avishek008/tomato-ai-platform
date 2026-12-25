# Verification record

Run on 25 December 2026 on an Ubuntu HP notebook with 3.7 GiB RAM. The application revision was `d45bbe7`. The three verification files were untracked at run time and committed afterward in `3130578`.

## Release checks

| Check | Observed result |
| --- | --- |
| Python dependency consistency | No broken requirements |
| Alembic database revision and migration head | Both `e825fa31d640`, manually compared |
| Backend | 1,027 passed, plus 35 subtests, in 76.81 s |
| Frontend | 49 passed, 0 failed, 0 skipped in 1.169 s |
| Production frontend | TypeScript check passed. Vite 7.3.8 built 2,309 modules in 20.32 s |
| Evaluation smoke test | v1 matched 0/2, v2 matched 2/2. Four request IDs matched settlements and traces |
| Evaluation accounting | 24 mock tokens and ₹0.00056 simulated cost |
| Benchmark reconciliation | 42 requests, 42 matching traces and 42 matching settlements. No outstanding holds |
| Cleanup | Both synthetic teams suspended and temporary keys revoked |

One warning remains. Starlette flagged the use of httpx with TestClient as deprecated. Test a compatible client migration separately. The 19 refund tests are already included in the backend total.

## Local HTTP benchmark

| Concurrent clients | Measured requests | p50 | p95 | Maximum | Requests/s |
| ---: | ---: | ---: | ---: | ---: | ---: |
| 1 | 20 | 220.8 ms | 243.7 ms | 320.8 ms | 4.41 |
| 4 | 20 | 286.9 ms | 652.6 ms | 679.3 ms | 11.02 |

Four clients delivered about 2.50 times the throughput, with a 2.68-fold increase in p95. The median rose by 66.1 ms. These samples show a throughput and latency trade-off. They do not identify its cause.

The script starts loopback Uvicorn processes, uses one gateway worker and a fresh team, and sends two warmups followed by the two measured batches in order. All calls request a fixed mock model, temperature zero and up to 32 completion tokens. The evaluation header forces cache bypass. The shared HTTP client sends short, non-streaming requests. The client timer covers the POST up to receipt of the response body, including the mock provider’s approximately 100 ms delay. Throughput divides completed requests by batch wall time. Successful completion requires all samples to pass validation.

Percentiles use nearest rank. With 20 observations p95 is the 19th sorted latency. Warmups count for trace and ledger reconciliation only. The verifier checks unique IDs, one successful primary attempt, response token counts, simulated prices and zero remaining holds. Trace persistence is checked after the timed batches.

This is one small local smoke test. It cannot establish production capacity, gateway-only overhead, live-provider latency, time to first token or performance for 40 simultaneous teams. A stronger follow-up would repeat longer runs with multiple teams, record resource utilisation, and compare streamed, cached and direct-provider baselines under matched conditions.

## Reproduce

Follow [Setup](SETUP.md) first. Use disposable development databases and leave PostgreSQL and Redis running. Stop other development servers to conserve memory.

```bash
source .venv/bin/activate
bash scripts/check_release_local.sh --run-mock
```

Compare the two Alembic revision lines yourself. The script prints both and does not fail on a difference. The evaluation and performance checks create persistent synthetic records in the configured database. Normal cleanup revokes the keys and suspends the teams. An interrupted run may require manual cleanup. Repeat runs can change dashboard totals.

For just the timed workload use `python -m scripts.check_gateway_performance --run-mock`. Do not substitute these measurements for results from a different machine.
