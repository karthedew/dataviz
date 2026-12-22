# Notebook loading measurements

Measured locally on 21 December 2026 against the original server on port 8765
and the composed notebook application on port 8876. These are development-machine
measurements, not production budgets. The new application used its bundled
24-hour sample; the original Space Weather page used its current publication.

## Where the time goes

The outer page is fast: roughly 1–4 ms for a warm HTTP response. The new shell is
493 KB; the original Space Weather response was 234 KB and its atlas root was
4.11 MB. The Studio wrapper and
presentation routes each take roughly 10–20 ms. Neither outer-page generation nor
the raw route latency explains the observed delay.

Using the in-app browser, three warm full reloads were timed from reload until
the actual solar Play button was visible. Before the transport optimizations,
Space Weather took 718–877 ms, versus 95–156 ms for the original. Lightning took
1,269–1,572 ms until its notebook controls appeared and 1,479–1,786 ms until its
map controls appeared. The latter does not wait for remote high-resolution tiles.
These timings include browser-tool overhead, so small differences are not
meaningful. They establish the extra notebook/session startup cost rather than
an exact frame-rendering benchmark.

After the changes, three warm reloads with the test suite stopped produced:

| Readiness milestone | Before median | After median | After range |
| --- | ---: | ---: | ---: |
| Space Weather Play control | 720 ms | 651 ms | 646–657 ms |
| Lightning notebook controls | 1,282 ms | 1,156 ms | 1,106–1,298 ms |
| Lightning map controls | 1,498 ms | 1,376 ms | 1,346–1,484 ms |

The local improvement is modest (about 8–10% at these medians), and three runs
do not establish a production percentile. The live Studio DOM also confirmed a
session JavaScript URL instead of the previous inline base64 runtime.

## Changes

Workspaces now reuse a browser runtime instead of embedding the same base64 script
into every output. Ordinary hosted sessions load a versioned application asset.
Studio can start kernels without host request metadata, so those sessions, like the
editor, register the script once as a Marimo virtual file. Standalone exports still
embed the script and work without an application server.

| Hosted output | Before | After runtime reuse |
| --- | ---: | ---: |
| Space Weather | 241,330 B | 43,977 B |
| Fire | 609,829 B | 412,476 B |
| Lightning | 1,913,367 B | 1,716,014 B |

This removes 197,353 bytes per workspace, including 81.8% of the Space Weather
output, without changing the observations or component data. The table measures
the application URL; session virtual-file URLs provide nearly identical savings.

Static text assets are compressed once per file version and reused. Correct
content-version URLs receive immutable caching; unversioned or stale-version
URLs revalidate. Images retain their existing binary delivery. Notebook data and
user state do not inherit the public asset cache policy.
Cesium's application asset measured 6,109,251 bytes uncompressed and 1,786,344
bytes with gzip (70.8% smaller). The shared runtime was 44,693 bytes with gzip.

DataFrame-backed UI components now materialize only requested columns, and native
JSON scalar values avoid unnecessary pandas conversion. A profiled warm Lightning
notebook run fell from 516 ms to 405–434 ms; profiling adds overhead, and this
script executes all notebook cells, so it is not an HTTP or browser timing.

## Repeatable benchmarks

`scripts/benchmark_notebooks.py` records all samples as JSON, with one warm-up
and seven measured runs by default. Use the same checkout, bundled snapshot and
time window for comparisons. Stop test suites and other benchmarks while timing
browser readiness; run each kind of measurement separately.

```sh
OPENBLAS_NUM_THREADS=1 OMP_NUM_THREADS=1 .venv/bin/python scripts/benchmark_notebooks.py \
  --output /tmp/notebook-execution.json execution lightning fire space_weather \
  --profile /tmp/notebook-profiles
```

The execution command loads each notebook once and runs **all cells**, including
cells outside the current Studio view. It records parse time separately, measures
execution without the profiler, then writes an optional separate `.prof` run.
The output size uses hosted asset URLs. This is useful for finding Python work;
it excludes session startup, browser rendering and remote imagery.

Seven warm execution runs on the bundled 24-hour snapshot measured medians of
234 ms for Lightning, 32 ms for Fire and 25 ms for Space Weather. Lightning's
profile attributes about 80 ms to repeated DataFrame record conversion and
68 ms to clustering. Those are profiled costs, not additive estimates of the
unprofiled run. Its 1.72 MB observation output remains much larger than Fire's
412 KB and Space Weather's 44 KB.

To measure an actual response, copy its full URL from the current browser session:

```sh
.venv/bin/python scripts/benchmark_notebooks.py --output /tmp/notebook-transfer.json \
  http 'http://127.0.0.1:8876/.../@file/current-runtime.js'
```

This requests gzip and reports wire bytes, decoded bytes, encoding, cache policy
and complete response time without a browser cache. Use `--encoding identity`
after the URL for an uncompressed comparison. Session file URLs expire, so keep
the corresponding notebook open and obtain new URLs after restarting or
reloading it. HTTP transfer time is not a browser-readiness measurement.

## Notebook asset compression

The application now compresses text assets served through the notebook mounts,
including Studio's session runtime and generated Earth documents. This uses
Starlette's streaming middleware at our ASGI boundary instead of modifying
Studio. Only JavaScript, CSS, JSON, SVG and HTML asset routes qualify; binary
imagery, API responses, WebSockets and event streams retain their existing
delivery. Range and HEAD requests also retain native behavior. Existing cache
policy and CORS headers are preserved, and compressed ETags become weak validators.

The live Fire notebook confirmed the transport reduction:

| Session asset | Before wire bytes | After wire bytes | Reduction |
| --- | ---: | ---: | ---: |
| Shared workspace runtime | 148,025 | 49,729 | 66.4% |
| Generated Earth document | 168,501 | 41,435 | 75.4% |

The runtime's seven-run loopback transfer median changed from 4.68 ms to 5.56 ms:
compression adds a small CPU cost locally. The benefit is fewer bytes on slower
connections; these figures alone do not establish faster browser readiness.
The actual Fire Earth document in this run already used shared `/assets` URLs
for its map libraries, so Cesium already received the earlier static compression.
Do not count that reduction again as a new Studio improvement. Live requests also
confirmed that explicit `gzip;q=0`, byte ranges and HEAD retained their expected
responses. Regression tests cover streaming bytes, private cache policy, CORS,
conditional requests, encoding negotiation and binary exclusions.

Seven browser reloads after this compression change did **not** establish a
general local startup improvement. Fire's medians moved from 792 to 745 ms for
its notebook and 993 to 961 ms for its map controls; Space Weather stayed near
885–894 ms. Lightning regressed from 1,183 to 1,447 ms for notebook controls and
1,395 to 1,642 ms for map controls. Fire also had an unexplained 3.9-second first
map sample after the change. All samples, including outliers, are retained in
[`performance-samples.json`](performance-samples.json). These observations leave
session and frame startup as an unresolved source of latency and variability.

## Lightning execution

Profiling identified the detector's repeated NumPy timedelta comparisons as a
specific CPU cost. The detector now converts its microsecond timestamps to Python
integers once per region, then compares those values inside the active-seed loop.
This keeps the inclusive gap, nearest-seed tie order, fixed seeds and missing-time
behavior intact. No clustering thresholds or event definitions changed.

An alternating comparison loaded the original and optimized detector in one
process, warmed both, and measured seven pairs with test suites stopped:

| Operation | Original median | Optimized median | Reduction |
| --- | ---: | ---: | ---: |
| Baseline detector | 58.77 ms | 11.17 ms | 81.0% |
| Complete Lightning notebook | 227.79 ms | 179.29 ms | 21.3% |

The notebook comparison substituted only the detector implementation. Both
versions emitted the same 1,716,014-byte observation output. All retained arrays,
coordinates and event metadata were identical under `xarray.assert_identical`
for the baseline, compact, bright-cluster and top-10% detector inputs. Regression
tests cover seed ties, exact and just-over-gap microseconds, missing times,
dateline geometry, replay membership and the existing named models.

These CPU savings were measured **after** the browser compression comparison
above. They should not be presented as a measured end-to-end browser speedup.
The maintained execution benchmark can track this cost on future revisions;
the paired raw results are in the same JSON record.

## Remaining costs

Marimo and Studio still initialize a live notebook session through nested frames.
The new architecture consequently has more startup work than the original
pre-rendered dashboard. These changes do not claim to remove that entire gap.
Lightning also sends records to several independent views; reducing that further
requires a shared data transport that preserves reactive selection and standalone
notebook behavior. Host request metadata is absent on some Studio session paths;
the session runtime can therefore use virtual files even when a later Earth
output uses the shared application assets. Both text delivery paths are now
compressed, but session files are still scoped to their original session.
Remote imagery and first-time WebGL initialization vary by
network and hardware and are not covered by the local warm-load figures.

Repeated session teardown also produced a Marimo `Lifespans._manager` warning
(`generator didn't stop after athrow()`). The application continued to serve and
shut down successfully; the dependency lifecycle issue remains to be isolated.

The checks cover hosted versus standalone runtime output, cache revisions,
compression negotiation and HTTP conditional/range delivery. Repeat the browser
readiness measurements after changes to session bootstrapping or large component
payloads; HTTP response time alone is insufficient.
