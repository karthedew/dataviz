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
Studio starts kernels without host request metadata, so those sessions, like the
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

## Remaining costs

Marimo and Studio still initialize a live notebook session through nested frames.
The new architecture consequently has more startup work than the original
pre-rendered dashboard. These changes do not claim to remove that entire gap.
Lightning also sends records to several independent views; reducing that further
requires a shared data transport that preserves reactive selection and standalone
notebook behavior. Studio's missing request metadata also means its map assets
use session files rather than the application's shared asset URLs; the static
compression figures above do not describe those virtual-file responses.
Remote imagery and first-time WebGL initialization vary by
network and hardware and are not covered by the local warm-load figures.

Repeated session teardown also produced a Marimo `Lifespans._manager` warning
(`generator didn't stop after athrow()`). The application continued to serve and
shut down successfully; the dependency lifecycle issue remains to be isolated.

The checks cover hosted versus standalone runtime output, cache revisions,
compression negotiation and HTTP conditional/range delivery. Repeat the browser
readiness measurements after changes to session bootstrapping or large component
payloads; HTTP response time alone is insufficient.
