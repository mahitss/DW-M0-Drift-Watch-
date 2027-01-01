# DW-M020 · Load and database recovery

**Verified locally** against DriftWatch v1.6.0 serving code at c6d09df,
Python 3.12.13 on Windows and Docker PostgreSQL 16.16. No model changes.

## Reproduce

From the repository root with the locked app environment, Docker, the UCI
hourly data and both trusted serving artifacts available, run

```sh
python scripts/pg_backup_restore_check.py --load 120
```

Omit --load for just the recovery fixtures and restore. The script starts
a disposable postgres:16-alpine container on a random loopback port
(measured image digest sha256:e7642ac3e515e24afb33f63eb6a21f3326e4c0ae6110129f5ef206ee48502c93).
It generates credentials and a database name, replaces inherited application
settings and uses Docker exec only in that new container for destructive
operations. The dump stays inside it. Cleanup removes the container and its
anonymous volume. The local HTTP webhook exception is confined to the drill.

For load alone against a disposable API, export DRIFTWATCH_READ_API_KEY and
DRIFTWATCH_INGEST_API_KEY matching its keys, then run
`python scripts/load_test.py --port 8000 --seconds 120 --clients 4 --allow-writes`.
This writes real runs and can trigger configured webhooks.

## Measured HTTP results

Four asynchronous clients and one Uvicorn server thread shared a host
process. Each client cycled the four paths with a different starting path,
waiting for each response. One warm-up per route was excluded. Health was
public, metrics and history used read scope and replay used ingest scope.
The labeled normal window 1 warm-up returned AVAILABLE risk. OMP_NUM_THREADS
was 1. The drill raised the ingest cap from 30 to 600 per minute to measure
processing time. The run admitted work for 120 seconds and took 121.0749 s
including drain. RPS uses that full interval. Percentiles use nearest rank
on client elapsed milliseconds including response reads. Non-200 and
transport failures count as errors.

| Route | HTTP 200 | RPS | p50 ms | p95 ms | p99 ms | Errors |
|---|---:|---:|---:|---:|---:|---:|
| GET /health | 340 | 2.808 | 14.547 | 27.066 | 54.996 | 0% |
| GET /metrics | 341 | 2.816 | 26.345 | 56.283 | 96.241 | 0% |
| GET /monitor/runs?limit=10 | 342 | 2.825 | 61.925 | 93.539 | 144.969 | 0% |
| POST /monitor/run | 343 | 2.833 | 1191.349 | 2011.034 | 2543.256 | 0% |
| **All** | **1366** | **11.282** | **49.142** | **1458.637** | **2177.829** | **0%** |

Writes dominate the tail. The server serializes replay evaluation and
persistence under its writer lock. Closed-loop traffic slows as responses
slow. This single two-minute loopback sample cannot establish saturation,
production SLOs, multi-host throughput or long-term stability.

## Recovery evidence

Two missing-value CSV pairs triggered CRITICAL alerts before warm-up.
The first was resolved through the API. A local HMAC-checking receiver
returned 204 then deliberately returned 503 for the second. The retry
worker stayed off. Those outbound calls are separate from measured API traffic.

After graceful API shutdown, pg_dump -Fc and archive catalog inspection took
0.959 s. Dropping the database, recreating it, checking for zero public
tables and running single-transaction pg_restore took 1.603 s. The table
checks below ran before API restart. Every ordered row was serialized with
sorted JSON keys and hashed per table with SHA-256.

| Table | Before | Restored | Digest |
|---|---:|---:|---|
| monitoring_runs | 346 | 346 | Match |
| feature_drift_results | 2412 | 2412 | Match |
| alerts | 346 | 346 | Match |
| model_registry | 2 | 2 | Match |
| webhook_deliveries | 2 | 2 | Match |

Both ID sequences retained last_value 346 and is_called true. Both snapshots
had 344 unresolved INFO rows and one resolved and one unresolved CRITICAL.
The queue retained one DELIVERED (204) and one PENDING (503), each with one
attempt, including retry timestamps and error fields. The restarted API
passed /ready and returned 346 runs (343 measured, one warm-up, two fixtures).

This tests logical database loss with an intact cluster. Off-host recovery,
role recreation, point-in-time recovery and production RTO/RPO remain open.
Caddy 2.11.9 returned `Valid configuration` for the [TLS blueprint](PRODUCTION_DEPLOYMENT.md).
An isolated Caddy container with DW_API_DOMAIN=api.localhost returned HTTP
308 on /metrics. Python verified the temporary CA chain and hostname over
TLS 1.3. GET /metrics, /webhooks/deliveries, /grafana and /prometheus each
returned 404 with HSTS max-age=31536000 and nosniff. Windows curl could
not establish local CA revocation status. No public CA or upstream was
involved in this edge check. Reserve localhost for the internal listeners.
Public TLS and external isolation require staging verification. Level 3 remains
appropriate pending those checks and representative longer load tests.

## DW-M021 · POST /monitor/run profiling

The labeled normal replay repeats a fixed scenario. Reference fitting, model
loading and batched feature inserts were already shared or batched. Rebuilding
the same windows inside the writer lock cost 945.669785 ms per warm evaluation
on average, including inference and explanation. The optimized path deep-copies
a previously computed evaluation in 0.427170 ms on average. The cache belongs
to one Monitor, keyed by scenario, window and label mode (at most 120 entries).
Restart after replacing artifacts or configuration. Each first use still
evaluates the full prefix with its alert history. Live batches bypass the cache.

Run `python scripts/profile_monitor.py` in the environment above. For the
baseline, use the same profiling script with backend/service.py from f3c2836.
The harness measures one cold request followed by 20 sequential warm requests
over real HTTP and PostgreSQL 16.16. It uses an admin key, with hooks disabled.
Numbers are arithmetic means in milliseconds. Nested spans are subtracted
from the enclosing stage. Zero indicates no call. These are separate from
the four-client benchmark and include instrumentation overhead.

| Exclusive stage | Before ms | After ms |
|---|---:|---:|
| Historical state read (stream only) | 0 | 0 |
| Reference lookup | 0.007885 | 0 |
| Scenario construction | 47.070885 | 0 |
| Feature engineering | 94.713525 | 0 |
| Model A prediction | 144.230660 | 0 |
| Feature drift tests and FDR | 242.835550 | 0 |
| Prediction KS | 6.939665 | 0 |
| Isolation Forest scoring | 72.727305 | 0 |
| Model B prediction including attribution calls | 38.842660 | 0 |
| Explanation excluding predictions | 30.220050 | 0 |
| Alert engine update | 0.024105 | 0 |
| Remaining evaluation including thread limits or cache copy | 268.057495 | 0.427170 |
| Insert runs, features and alerts including serialization | 136.139925 | 99.413215 |
| Writer lock, transaction setup, commit and remaining record_run | 256.586330 | 67.905365 |
| Webhook notification check | 0.003015 | 0.002695 |
| HTTP, scheduling and remaining client time | 22.144780 | 13.811245 |
| **Total** | **1360.543835** | **181.559690** |

Cold reference initialization including training inference and forest fit
was 3378.3915 ms before and 4753.2848 ms after. No cold-start improvement
is claimed. Transaction time varied despite unchanged database code.
Both profiles produced 21 runs with seven feature rows each. The SHA-256
of ordered joined run, state, alert and feature values excluding creation
timestamps was identical in both runs
(`acbd313b29021ee361cb252d40e85cf713266e9947fe064aff6981618b4a2fb9`).
The cache never contains IDs or creation times. Every replay still goes
through scoped authorization, admission, a new atomic insert and notification.

### Four-client comparison

The original DW-M020 run above and DW-M021 used the same
`python scripts/pg_backup_restore_check.py --load 120` workload from
scripts/load_test.py, a 600/min ingest cap and PostgreSQL 16.16. The
optimized run lasted 120.6633 s including drain. All 1,365 requests
succeeded. A post-processing change reports successful-only timings
separately if any requests fail.

| Metric | DW-M020 | DW-M021 |
|---|---:|---:|
| POST /monitor/run p50 ms | 1191.349 | 492.483 |
| POST /monitor/run p95 ms | 2011.034 | 1224.884 |
| POST /monitor/run p99 ms | 2543.256 | 1647.678 |
| Successful measured writes | 343 | 342 |
| Overall RPS | 11.282 | 11.312 |
| Overall error rate | 0% | 0% |
| GET /health p95 ms | 27.066 | 386.500 |
| GET /metrics p95 ms | 56.283 | 547.810 |
| GET /monitor/runs p95 ms | 93.539 | 527.604 |

Replay p50, p95 and p99 fell 58.66%, 39.09% and 35.21%. Overall throughput
was nearly flat. Read latency increased substantially. These runs took
place at different times and host conditions varied (even the independent
drop/recreate/restore took 46.977 s versus 1.603 s). The data cannot isolate
the cause of the read slowdown. Repeat interleaved runs on a dedicated host
before setting an SLO. The measured replay gains do not apply to unique
live batches or first requests for a key.

Recovery again matched all five table hashes, including 345 runs, 2,405
features, 345 alerts, two registry entries and two deliveries (one DELIVERED,
one PENDING). Both sequences and the restarted API total matched.

## DW-M022 · Live batches and read latency

### What changed

The service reuses native thread-pool discovery per Monitor, still entering
and restoring the two-thread limit on each evaluation. It reuses the validated
batch timestamps for the end time and lazily loads the partial-batch reference
once per Monitor. Restart on reference or native library changes. For each
eligible categorical feature the drift engine now aligns category counts once
instead of four times. Chi-square, sparse-cell detection, PSI and JS consume
that same table. Formulas, BH correction, frozen models, stream state checks
and atomic writes are unchanged. No live evaluation or GET response is cached.

### Fixed-work PostgreSQL 16.16 trials

Run `python scripts/benchmark_live.py` from the repo root with the same
prerequisites as DW-M020. Use an independent Python process and disposable
PostgreSQL container per trial. For A use backend and src from fee80bb with
the new harness. For B use DW-M022. Run sequentially in A1, B1, B2, A2 order.
All trials used one Uvicorn thread and four closed-loop HTTP clients on
loopback in the same process, scoped keys, 600 ingests/min, OMP_NUM_THREADS=1
and no webhook target. Use file redirection for the structured request logs.

Each client cycles through health, metrics and history (limit 10), then a
write in mixed phases. After one excluded replay cycle per client, each
performs 40 read-only cycles, 40 cached labeled normal replays and 20 labeled
live batches on its own stream. The last phase uses 16,000 distinct UCI rows,
four chronological 4,000-row slices in CSV order, 200 rows per request.
Frozen Model A predictions are prepared before timing as required by the batch
contract. This is a throughput fixture including training rows, not a model
accuracy test. The fixed workload replaces the earlier timed loop to hold
row counts and input contents constant. Phase RPS includes all verbs.

| Trial | Live POST p50 ms | p95 ms | p99 ms | Live mix RPS | Reads only RPS | Replay mix RPS |
|---|---:|---:|---:|---:|---:|---:|
| A1 | 1084.981 | 1472.722 | 1708.239 | 12.619 | 53.986 | 43.177 |
| B1 | 745.825 | 901.176 | 953.540 | 17.529 | 50.957 | 52.483 |
| B2 | 750.940 | 941.299 | 1035.843 | 17.360 | 63.000 | 55.554 |
| A2 | 939.367 | 1100.631 | 1194.258 | 15.114 | 55.527 | 56.365 |

Means of the two trial percentiles fell 26.06% at p50, 28.40% at p95
and 31.46% at p99. Mean live-mix throughput rose 25.80%. These are not
pooled percentiles. With 80 live writes per trial, nearest-rank p99 is the
maximum. Two repetitions cannot establish an SLO. Each trial completed
1,440 measured requests with no HTTP failures and persisted 244 runs
including warm-up. The 560 joined live feature rows per trial had the same
SHA-256 across all four runs after ordering by stream, run and feature and
excluding generated IDs and creation timestamps. The digest covers run
payloads, stream states, alerts and feature results
(`fb526445ca9418bde5b3ec7ba8f70326865985ac83fabd5fe943279c9fd84126`).

### Read latency diagnosis

Original structured request logs (excluding warm-up and restart) separate
middleware elapsed time from client wall time. The middleware clock starts
after dispatch to the app and stops before log output and body transmission.
It includes thread scheduling and handler execution. The client also pays
for transport, connection scheduling, response reads and contention with the
server in the same Python process. Client and middleware percentiles are
independent summaries, not paired differences.

| Read | DW-M020 p95 client / middleware ms | DW-M021 p95 client / middleware ms |
|---|---:|---:|
| Health | 27.066 / 4.130 | 386.500 / 36.987 |
| Metrics | 56.283 / 35.018 | 547.810 / 252.024 |
| History | 93.539 / 67.019 | 527.604 / 259.494 |

DW-M021 health's **maximum** middleware time was 127.564 ms, below the
client median of 186.925 ms. Health checks files and takes neither the
writer lock nor a DB connection. A database-only explanation is ruled out.
Metrics and history did also slow inside middleware. Both execute fresh
snapshot queries. Those historical spans cannot distinguish connection
checkout, SQL execution and worker scheduling. No read handler changed
in DW-M021 or DW-M022.

Matched client p95 below is in milliseconds, ordered health / metrics /
history. The harness correlates each client response with its middleware
log by request ID.

| Trial | Reads only | Replay mix | Live mix |
|---|---|---|---|
| A1 | 103.039 / 105.399 / 124.575 | 115.715 / 143.291 / 136.932 | 29.828 / 115.311 / 124.386 |
| B1 | 115.253 / 126.639 / 134.163 | 82.820 / 106.157 / 112.681 | 56.793 / 74.864 / 111.059 |
| B2 | 82.844 / 97.889 / 99.124 | 92.913 / 100.385 / 114.140 | 55.062 / 64.005 / 112.568 |
| A2 | 108.129 / 104.507 / 121.226 | 74.175 / 98.500 / 92.782 | 35.757 / 38.232 / 74.154 |

Run `python scripts/benchmark_live.py --read-probe` to reproduce a separate
control with four warm-up records, no further writes and 60 reads per path
per phase. A 300 ms pause before each call is excluded from latency.

| Pause ms | RPS | Health median ms | Client p95 health / metrics / history ms |
|---:|---:|---:|---|
| 0 | 52.844 | 58.423 | 100.204 / 102.034 / 106.735 |
| 300 | 11.145 | 35.287 | 182.091 / 71.665 / 94.745 |
| 300 | 11.346 | 35.742 | 53.900 / 73.239 / 88.969 |
| 0 | 64.233 | 51.062 | 84.025 / 90.583 / 84.254 |

Faster writes let closed-loop clients issue reads sooner. Pacing alone
changed typical latency even with no writes. Live-mix health p95 increased
in both optimized trials. The much larger historical regression did not
repeat even on unchanged DW-M021 code. Shared-host scheduling and request
timing are plausible contributors. The original logs cannot establish a
single cause. Use separate load-generator and server hosts, a fixed arrival
rate and pool/SQL timing before assigning a production read SLO.

## DW-M023 · Fixed-arrival health isolation

Use the locked environment, Docker and the trusted data and artifacts above.
Run separately from the repository root, without other benchmark jobs.

```sh
python scripts/benchmark_health.py
python scripts/benchmark_health.py --short-switch
```

Each process starts a fresh PostgreSQL 16.16 container and one local Uvicorn
server. After warm-up, four 20-second phases schedule 200 health probes
each at 100 ms intervals. The two middle phases also schedule 40 labeled
POST /monitor/run calls each at 500 ms intervals, offset 50 ms from the
health clock. They use four ordered streams of 200-row UCI batches from
the DW-M022 fixture. No live result is reused. Absolute monotonic deadlines
are independent of completion. Each phase drains before the next starts.

The client and server share one Python process, with separate event loops.
Client latency starts when the client coroutine wakes. Scheduled latency
starts at the target deadline and includes late starts. The probe reports
nearest-rank p50, p95 and p99 in ms. Middleware time comes from request
IDs. Benchmark-only instrumentation times AnyIO submission to worker entry,
the health service including file checks, and SQLAlchemy pool.connect
including pre-ping. Borrowed tokens and checked-out connections are sampled
before dispatch and checkout respectively. These spans overlap and their
percentiles must not be added.

### Default interval

| Phase | Client p50 | p95 | p99 | Scheduled p95 | Middleware p95 | Dispatch p95 | File checks p95 |
|---|---:|---:|---:|---:|---:|---:|---:|
| Idle 1 | 25.287 | 153.314 | 250.732 | 176.342 | 14.824 | 3.635 | 3.033 |
| Mixed 1 | 39.765 | 231.738 | 401.144 | 314.005 | 30.338 | 8.697 | 7.655 |
| Mixed 2 | 50.260 | 150.961 | 189.396 | 160.531 | 24.246 | 7.098 | 7.469 |
| Idle 2 | 30.203 | 349.451 | 523.607 | 418.102 | 13.806 | 6.687 | 2.001 |

Health used zero database connections. No connection was already checked
out at the sampled write checkouts. Write checkout p95 was 14.638 and
19.122 ms. At most three of 40 AnyIO tokens were already borrowed. The
largest client p95 occurred without writes. Health start lag p95 reached
79.359 ms in that idle phase. The load generator itself experienced delays.

### Benchmark-only 1 ms CPython switch interval

| Phase | Client p50 | p95 | p99 | Scheduled p95 | Middleware p95 | Dispatch p95 | File checks p95 |
|---|---:|---:|---:|---:|---:|---:|---:|
| Idle 1 | 19.710 | 40.084 | 192.350 | 51.741 | 6.673 | 1.559 | 1.021 |
| Mixed 1 | 27.292 | 84.389 | 133.875 | 98.669 | 12.272 | 2.287 | 4.473 |
| Mixed 2 | 44.711 | 295.336 | 443.444 | 320.964 | 24.116 | 7.594 | 10.991 |
| Idle 2 | 20.647 | 59.609 | 147.980 | 70.204 | 6.104 | 1.414 | 1.302 |

All 1,600 measured health calls and 160 live writes across the two runs
returned HTTP 200. The short-switch run also recorded zero health checkouts
and at most three borrowed tokens before dispatch. A shorter interval did
not consistently improve mixed p95. It affects both client and server
threads and cannot isolate GIL wait from OS scheduling. The observed
middleware and dispatch tails grew under writes, but neither database pool
wait nor exhausted worker capacity explains health latency here. No pool,
interpreter or endpoint changes are justified. Keep the file checks so
missing artifacts remain visible. A separate load host and scheduler traces
would be needed to attribute the remaining variance.

## DW-M028 | Fixed arrivals and local SLO gate (2026-12-31)

Run `python scripts/benchmark_live.py --rps 4 --seconds 120` from the
repository root with Docker running and the local serving artifacts available.
Omit --rps for the original fixed-work trial. The new mode schedules every
250 ms from a monotonic clock, cycling through the four routes independently
of completions. It uses scoped keys and a labeled normal scenario replay.
The replay measures a different workload from the 200-row live batches.
Four warmup cycles (one per worker) precede measurement.

| Route | p50 ms | p95 ms | p99 ms | p95 / p99 limits ms | Errors | Gate |
| --- | ---: | ---: | ---: | ---: | ---: | --- |
| GET /health | 29.473 | 45.320 | 92.993 | 100 / 250 | 0/120 | PASS |
| GET /metrics | 71.210 | 151.860 | 296.147 | 250 / 500 | 0/120 | PASS |
| GET /monitor/runs?limit=10 | 63.781 | 136.424 | 314.983 | 250 / 500 | 0/120 | PASS |
| POST /monitor/run | 115.423 | 485.587 | 1127.545 | 1500 / 3000 | 0/120 | PASS |

PostgreSQL 16.16, 480/480 HTTP 200, 4.0 offered and completed RPS.
All routes had 0% errors against a 1% ceiling. These are proposed local
budgets. Unrounded nearest ranks include queueing from scheduled arrival
through response and failed requests. Transport failures, non-200 responses
and missing labeled risk count as errors. A failed gate exits 1.
This single-host run includes scheduler delays and leaves only two samples
at or above each p99. It cannot establish production capacity or a tail SLA.

### Restore from a staged copy

Run with a new manifest path outside the repository. Both options are
independent. Omit `--retain` to skip rotation or `--manifest` to skip the receipt.

```sh
python scripts/pg_backup_restore_check.py --retain 2 --manifest ../drill-receipt.json
```

PostgreSQL 16.16 created a custom-format dump. Three copies of this one
archive crossed the container boundary. The drill verified each SHA-256
before evicting the oldest, checked the two remaining filenames, then
copied the newest back under a different path and checked its digest
before dropping the disposable database. The output was:

```text
archive sha256 908a26fc28a5f73287b2134b8affe14a15c7e801b1a8f34ccb91f7e37de53b6b
rotation 3 copies, retained 2
dump + catalog seconds 3.996
drop + recreate + restore seconds 2.813
monitoring_runs max 2 next 3
alerts max 2 next 3
Restore and API restart passed
```

The first timing includes staging and verification. The second includes
checking that the recreated database was empty. The five public tables
matched by count and SHA-256 over all ordered rows.

| Table | Before | Restored |
| --- | ---: | ---: |
| monitoring_runs | 2 | 2 |
| feature_drift_results | 4 | 4 |
| alerts | 2 | 2 |
| model_registry | 2 | 2 |
| webhook_deliveries | 2 | 2 |

One CRITICAL alert was open and one resolved. Each webhook had one attempt,
one DELIVERED (204) and one PENDING (503). Both sequences matched at
`(2, true)` before the next-ID probes. The verified JSON receipt contains
the archive digest, table hashes, counts and sequence state. The drill
removes the host copies and disposable database container. Only the optional
receipt survives. This simulates rotation on one host. Independent storage,
backup authenticity, multiple recovery points and site loss remain untested.

## DW-M029 | Independent hosted recovery (2026-12-31)

[Actions run 52929642676](https://github.com/mahitss/DW-M0-Drift-Watch-/actions/runs/52929642676)
passed both jobs at `6238c764a9a630547d84cd254a6b61bcadd843fb`.
The [workflow](../.github/workflows/offhost-dr.yml) runs on separate
GitHub-hosted Linux VMs. The SHA-256 fingerprints of the Linux boot IDs
began with `f190a7b388e0` and `aa6ff2320f03`. Recovery rejects reuse.
Both jobs reported PostgreSQL 16.16.

The source created two synthetic CSV comparisons through FastAPI,
resolved one alert and exercised a loopback webhook receiver. It removed
its disposable database container before uploading the custom-format
archive with one-day retention. The second VM downloaded the archive,
checked it against the source job output on the VM and inside the target
container, then restored in a single transaction into an empty database.

| Evidence | SHA-256 |
| --- | --- |
| Archive | `d37b862715cf50603f42f43d91097527c3f8aeffb204505e3485714da1375a7b` |
| Canonical state | `746107f413654705de9ac6db05af18556cbe958c2a092cf19e1f84743cb58a09` |

Ordered row hashes matched for runs (2), feature results (4), alerts (2),
registry entries (2) and webhook deliveries (2). One CRITICAL alert was
resolved and one open. DELIVERED/204 and PENDING/503 each had one attempt.
Both sequences had maximum ID 2 and returned 3. FastAPI TestClient read
two runs and two deliveries after restoration.

This verifies recovery across independent VMs through GitHub artifact
storage. It does not establish physical site separation, an independent
provider or security domain, immutable retention, production RPO/RTO,
or model availability. Never upload a production dump to this workflow.
Once on the default branch, use workflow_dispatch to repeat with fresh
synthetic data.

### Fixed arrivals with live batches

Run `python scripts/benchmark_live.py --live --rps 4 --seconds 120`.
Omit `--live` to reproduce the DW-M028 replay workload. Both use the same
four routes, replay warmup, scheduled-arrival clock and 1% error ceiling.
Each measured POST in live mode carries 200 labeled hourly UCI observations
and predictions precomputed with frozen Model A. Preparation is outside
the timer. The requests exercise live monitoring, not external data capture
or forecasting accuracy. The first 80 scheduled writes round-robin across
four chronological streams of 20 non-overlapping batches. Later writes
reuse observations under fresh stream IDs. No response gates the next arrival.

**4 RPS failed.** PostgreSQL 16.16, 480 scheduled, 305 HTTP 200,
175 client timeouts (36.4583%). The harness reported 1.34 completions/s
including errors and drain time. Each row covers 120 scheduled requests.

| Route | p50 ms | p95 ms | p99 ms | Error % | HTTP 200 | Gate |
| --- | ---: | ---: | ---: | ---: | ---: | --- |
| GET /health | 143823.492 | 227677.647 | 228946.663 | 35.83333 | 77 | FAIL |
| GET /metrics | 144109.667 | 228009.290 | 229600.727 | 36.66667 | 76 | FAIL |
| GET /monitor/runs?limit=10 | 145629.611 | 227824.291 | 229450.547 | 35.83333 | 77 | FAIL |
| POST /monitor/run | 154728.184 | 260863.320 | 275765.903 | 37.5 | 75 | FAIL |

HTTPX recorded 166 pool timeouts, eight connect timeouts and one POST read
timeout. The database check failed closed with 76 live runs across four
streams, 76 alerts and 532 feature results, against 120, eight, 120 and
840 expected. One more write committed than was acknowledged. Reconcile
uncertain writes before retrying. No HTTP 500 was observed.

The client and API shared a Windows host and Python process. These totals
include client queueing, scheduler stalls and drain. A client pool timeout
does not identify a PostgreSQL pool bottleneck. Do not infer a server-only
latency regression from comparison with the earlier scenario run. Repeat
with a dedicated load generator and instrument client dispatch lag and server
resource use before setting a production admission limit.

**Lower-rate control also failed.** With `--live --rps 1 --seconds 120`
the client completed 0.991 requests/s including failures. Each route
returned 29 HTTP 200 responses and one HTTPX ReadError (3.33333%).
All four gates failed. The database contained 29 of 30 scheduled runs,
four streams, 29 alerts and 203 of 210 expected feature rows. Both trials
exited 1 on the persistence check. At 30 samples the p99 is the maximum.

| Route | p50 ms | p95 ms | p99 ms |
| --- | ---: | ---: | ---: |
| GET /health | 1326.973 | 12085.571 | 15192.344 |
| GET /metrics | 942.327 | 11789.785 | 13615.417 |
| GET /monitor/runs?limit=10 | 1592.355 | 13600.188 | 16092.616 |
| POST /monitor/run | 8746.319 | 27015.497 | 29215.461 |

## DW-M030 | Separating generator delay from writer contention

Run one trial at a time from the repository root. For example:

```sh
python -m scripts.benchmark_queue shared --rps 4 --seconds 60
python -m scripts.benchmark_queue isolated --rps 4 --seconds 60
```

Each invocation creates a fresh PostgreSQL 16.16 container and one API
process. In shared mode the client runs on a different thread in the same
interpreter. Isolated mode moves the same HTTPX generator and event loop to
a child process. The parent passes batches to the child through stdin.
Both modes share host CPU, memory and loopback networking. API instrumentation
wraps the actual lock, monitor evaluation and pool checkout for the trial.
Serving code, persistence and statistical calculations are unchanged.

The generator pre-encodes 200-row bodies, warms one connection and schedules
the DW-M029 route mix at absolute deadlines. Four live warmup writes use
separate streams and are excluded. The first 80 measured batches are unique.
Later cycles use fresh stream IDs. The 600/minute benchmark ingest limit
is higher than the application default of 30/minute. With one client IP and
25% writes, the default allows at most 2 mixed RPS in steady state.

The route gates use the original DW-M028 thresholds on scheduled latency,
including errors. Generator lag ends at coroutine dispatch. Pre-send time
ends at HTTPX's first HTTP/1.1 header-send event and includes connection
acquisition and setup. Server checkout measures SQLAlchemy pool acquisition
across all routes. Lock hold includes evaluation, database work and commit.
Lock demand is summed hold time divided by scheduled duration, including
work draining after the window. It can exceed 100%. Percentiles are nearest
ranks and cannot be added or subtracted to reconstruct one request.

### Same-host isolation control

Three sequential 60-second trials at 4 mixed RPS returned 240/240 HTTP
200 each. Every trial persisted 60 runs, 60 alerts and 420 feature records.
All four route gates passed. Values below are milliseconds.

| Mode | API / driver PID | POST dispatch lag p95 | POST pre-send p95 | POST p95 / p99 | Lock wait p95 |
| --- | --- | ---: | ---: | ---: | ---: |
| Isolated pilot | 2576 / 33772 | 22.619 | 11.141 | 500.993 / 634.479 | 0.003 |
| Shared | 9928 / 9928 | 26.197 | 7.892 | 371.282 / 473.885 | 0.002 |
| Isolated repeat | 30964 / 26956 | 16.901 | 7.447 | 285.243 / 380.550 | 0.002 |

The pilot used a thread-local context wrapper before the timing wrapper
was simplified. Shared dispatch lag exceeded both isolated observations,
but shared POST p95 fell between them. Neither mode reproduced DW-M029's
collapse at this rate. Changes since that trial include pre-encoding and
live warmup. Host conditions were not held constant across missions.
These data cannot attribute the previous timeouts to the GIL.

### Isolated rate sweep

After the controls, run isolated mode with (RPS, seconds) in this order:
(8, 120), (12, 60), (8, 120), (20, 40). The final run intentionally probes
overload. [Machine-readable results](DW_M030_RESULTS.json) contain all
seven trials in execution order. Each stage array lists p50, p95 and p99
in ms. The persisted totals exclude warmup. All seven trials combined
returned 4,160 HTTP 200 responses, including 1,040 labeled runs with
available risk, 1,040 alerts and 7,280 feature rows. No timeouts or 429s.

| Offered mixed RPS | Seconds | Completed RPS | Peak in flight | Drain ms | Writes | POST p50 / p95 / p99 ms | Gate |
| --- | ---: | ---: | ---: | ---: | ---: | --- | --- |
| 8 A | 120 | 7.984 | 3 | 235.034 | 240 | 213.132 / 354.454 / 398.817 | PASS |
| 12 | 60 | 11.974 | 5 | 128.935 | 180 | 253.740 / 763.434 / 1079.372 | PASS |
| 8 B | 120 | 7.985 | 4 | 223.915 | 240 | 220.050 / 442.581 / 698.714 | PASS |
| 20 | 40 | 18.336 | 24 | 3629.010 | 200 | 1175.076 / 4275.438 / 4360.156 | FAIL |

| Mixed RPS | POST lag p95 ms | Checkout p95 ms | Lock wait p95 ms | Evaluation p95 ms | Lock held p95 ms | Lock demand |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| 8 A | 20.192 | 8.109 | 0.002 | 271.429 | 320.721 | 41.36% |
| 12 | 18.335 | 17.717 | 391.728 | 337.423 | 413.288 | 71.00% |
| 8 B | 16.367 | 10.292 | 0.002 | 265.223 | 368.709 | 44.25% |
| 20 | 13.925 | 16.786 | 3993.062 | 283.590 | 328.198 | 108.13% |

**Repeatable local operating point: 8 mixed RPS** (six reads and two
200-row writes/s). Both 120-second trials met every SLO with less than
one write interval of drain. Across A and B the worse p95 / p99 in ms
was 68.873 / 95.149 for health, 81.874 / 123.068 for metrics and
65.853 / 145.764 for history. Twelve RPS passed once with materially
more lock contention. No precise maximum or long-duration SLA was measured.

At 20 RPS the arrival interval between writes was 200 ms. The serialized
critical section demanded about 216 ms per write on average. POST p95
rose from 1077.291 to 4318.110 ms between halves. Dispatch lag stayed
small and POST pre-send p95 was 13.530 ms. Writer wait dominated the
tail while all read gates passed. The measured queue forms at the global
writer around stream history, evaluation and commit. Preserve ordering
and atomicity in any future optimization. Do not raise the deployed
ingest cap on this evidence alone. Verify an independent load host and
longer soaks with representative streams before setting production limits.

## DW-M037 local replay check

The dashboard now loads only its active tab. In the API, each eligible
window still supplies a risk probability to the alert policy. Only the
last window needs an explanation. Isolation Forest evaluates rows from
up to 12 closed windows together, then each window uses its own valid
row count. Missing observations stay in their original windows.

### POST /monitor/run

FastAPI TestClient, in-memory SQLite, local CPU, frozen UCI assets.
Compared the service and window code from 786def9 with the revised code
in the same process. Each monitor first handled normal window 1 to load
its models. Each row below is a single previously uncached labeled
window-12 request. The baseline ran first on alternating rows, starting
with normal. Timing includes the API response and transaction.

| Scenario | Before (ms) | After (ms) | Matching response SHA-256 prefix |
| --- | ---: | ---: | --- |
| Normal | 927.34 | 696.51 | 63fa9ccbd2136cf1 |
| Gradual | 797.37 | 698.23 | 7a847b3f9724dcde |
| Sudden | 986.95 | 941.25 | 2835d8722b70bee2 |
| Concept | 1202.84 | 663.50 | 0ad829d0f7fe5caf |
| Recovery | 1705.65 | 847.50 | 68ec42e9236167d3 |
| Median across scenarios | 986.95 | 698.23 | 29.3% lower |

Fingerprints use the first 16 hex digits of SHA-256 over sorted-key JSON
after excluding generated id, run_id and created_at fields. This small
comparison measures replay latency only. Live-stream throughput, production
tail latency and multi-worker performance were outside this run.

### Retained reference data

Using pandas memory_usage(deep=True) including indexes, cached partitions
fell from 3,250,269 to 2,762,815 bytes by releasing validation data.
Reading only the seven drift columns reduced the incomplete-batch reference
from 2,274,987 to 681,372 bytes. With both caches populated their combined
estimate fell from 5,525,256 to 3,444,187 bytes (37.7%). This measures
DataFrame storage estimates, excluding models and other process memory.
