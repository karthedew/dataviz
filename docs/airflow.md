# Constellation Insights on the lakehouse

## Connect from the host

For the sibling `lakehouse` kind deployment, use the **reader** principal with the host routes. Run from the Constellation Insights checkout:

```sh
export POLARIS_URL=http://localhost:8181 S3_ENDPOINT=http://localhost:9100
uv run --locked --env-file ../lakehouse/k8s/.env.reader constellation-insights serve
# Or open an individual notebook:
uv run --locked --env-file ../lakehouse/k8s/.env.reader marimo edit notebooks/analysis.py
```

`POLARIS_URL` or a MarimoHub `lakehouse.env` in `MARIMOHUB_WORKSPACE_DIR` selects Polaris. Set `CONSTELLATION_INSIGHTS_STORAGE=local` for offline samples, local tests or the local collector. The Airflow tasks set `CONSTELLATION_INSIGHTS_STORAGE=polaris` explicitly. A missing publication, permissions error or storage outage never initializes a remote repository with the example data.

The [client](../src/constellation_insights/storage/polaris.py) uses the lakehouse's Polaris Icechunk extension and environment: `POLARIS_URL`, `POLARIS_REALM`, `POLARIS_CLIENT_ID`, `POLARIS_CLIENT_SECRET`, `CATALOG`, `NAMESPACE`, `S3_ENDPOINT` and, for registration, `S3_BUCKET`. It resolves locations through Polaris, requests read or read-write access, and renews scoped STS credentials. Use the endpoint reachable from each runtime. RustFS is accessed via path-style S3; no shared filesystem mount or root S3 keys are needed.

## Deploy or update the jobs

The lakehouse Airflow 3 scheduler already has the writer settings, `uv` and a read-only DAG mount. From this checkout:

```sh
export KUBECONFIG=../lakehouse/k8s/kubeconfig
kubectl -n airflow exec deploy/airflow-scheduler -c scheduler -- \
  airflow pools set constellation_writer 1 'Serialize Constellation Insights Icechunk writers'
uv run --locked python scripts/install_dags.py ../lakehouse/dags
```

Use your mounted DAG directory if different. The installer replaces only its generated `constellation/` bundle. Rerun after code or source declaration changes, between jobs. The DAG processor can take five minutes to discover new files. Alternatively deploy [the DAG file](../dags/constellation.py) with a complete checkout at `CONSTELLATION_INSIGHTS_ROOT` on every worker. Workers need a writable home cache and temporary directory, and access to the providers, Polaris, RustFS and Python packages. `uv` runs the locked Python 3.14 project separately from Airflow and caches source adapter environments.

In [Airflow](http://localhost:8080/), enable the `constellation` DAGs. For a fresh installation run **poll** first, optionally **seed** for missing history, then **publish**. A failed validation leaves the previous publication available. Keep all writers to one installation in the **same one-slot pool**, including historical jobs. Pause writers and wait for active tasks to finish before running a standalone writer against that namespace. The poll task collects up to four sources concurrently; local file locks only coordinate local installations.

| DAG | UTC schedule | What runs |
| --- | --- | --- |
| `constellation_poll` | Every 5 minutes | Due sources only, respecting each source's cadence, byte limits, refusal period and backoff. |
| `constellation_publish` | Hourly at :08 | Validate the last seven days from pinned archive inputs and publish the data and derived groups in one commit. Optional `end` (whole UTC hour) puts an older replay on a `week-…` branch. |
| `constellation_repair` | 00:17, 06:17, 12:17, 18:17 | Re-query the six-hour interval ending 24 hours before the scheduled hour, mapped across dated sources. |
| `constellation_backfill` | Manual | One mapped task per day (or partial day), up to 31 days per trigger. |
| `constellation_seed` | Manual | Collect thinned samples for gaps in the most recent week, in separate import datasets. |
| `constellation_maintenance` | Daily at 04:43 | Tag daily snapshots and reclaim superseded versions. No collected row is dropped: every source has `keep = "forever"`. |

## Repair and backfill

In **Trigger** for `constellation_backfill`, supply `source`, `start` and `end`, e.g.:

```json
{"source":"iem_metar","start":"2026-12-14T00:00:00Z","end":"2026-12-16T00:00:00Z"}
```

Use past timestamps with UTC offsets. The interval includes the start and excludes the end. `uv run --locked constellation-insights pipeline plan` identifies `dated` sources. Some catalogs query **revision or creation** dates instead of observation dates. For rolling-only feeds, normal polls revisit the provider window. To bypass HTTP validators and recheck an entire rolling response, trigger `constellation_repair` with e.g. `{"source":"usgs_quakes"}`. For a dated source, `{"source":"noaa_glm","hours":6,"lag_hours":12}` checks the six hours ending twelve hours before the run hour. `hours` accepts 1–24. Missing events do not necessarily mean a collection gap; these jobs recheck actual provider data.

Replay uses the same keys, version checks, sampling rules and download budgets as live collection. The file ledger skips unchanged objects and accepts newly issued keys or a newer modification time. Partial responses never remove unrelated rows. A repair with files still waiting releases the slot and retries the same interval up to four times. If capped, retry unfinished tasks after midnight UTC. Refusals also block live requests for a day. Check task logs and `constellation-insights pipeline status` for source health. Backfills leave the live polling cursor alone.

Archive changes are visible to a new **Analysis** session after commit. Republish for the weekly views, or wait for the hourly job. The weekly view requires stored orbits for the full window. Backfilled rows are kept like any other.

### Historical replays on the local lakehouse

The December 2026 backfill added twelve seven-day `week-…` branches to `constellation_atlas`, covering September 18 through December 11 (exclusive), UTC. These are sampled dashboard publications. They do not populate the separate raw source repositories. The rolling publication and daily tags cover subsequent dates. `/api/history` lists the actual cutoffs; each covers the preceding seven days. Choose up to 30 days per calendar selection.

- The ten tracks in each imported week are SGP4 estimates every three minutes from [archived CelesTrak elements](https://github.com/jtmiclat/celestrak-historical). Each snapshot records the source revision and element epochs. The usual ten-day epoch limit applies.
- The samples use IEM METAR temperatures, GOES-19 GLM flashes, USGS earthquake and HANS records, and EarthScope station lists. Historical [NOAA-20 VIIRS EFIRE](https://registry.opendata.aws/noaa-jpss/) coverage is sparse: up to four granules per day, strongest qualifying pixel per 5° cell per granule. Compare coverage before comparing fire counts to live FIRMS data.
- [NOAA GOES-19 XRS](https://data.ngdc.noaa.gov/platforms/solar-space-observing-satellites/goes/goes19/l2/data/) supplies flux peaks, flare summaries and a separate science location product. Historical three-hour Kp is from [GFZ Potsdam, Matzka et al. (2021)](https://doi.org/10.5880/Kp.0001), CC BY 4.0. Forecasts and detailed storm replays were not reconstructed.

For GOES-19 summary imports, run `uv run scripts/observations/solar_locations.py --cache /tmp/opencode/flare-input --output /tmp/opencode/located <weekly-solar-files...>` before publishing. Use the resulting `<week-end>/solar_events.json` in each staged week. The script matches science coordinates by flare ID and UTC peak. A region center requires an unambiguous SWPC assignment at the same start and peak and a matching region report within 24 hours. Check mapped counts as well as total counts before accepting a batch. The hourly Airflow publisher reads the rolling week; it does not revisit these imported branches.

## Storage and read performance

With the default `CONSTELLATION_INSIGHTS_PREFIX=constellation`, Polaris lists `constellation_source_<id>` per source, `constellation_runs` for attempts, `constellation_state` for polling state, and `constellation_atlas` for published snapshots. Match the prefix on writers and readers. A worker restart does not lose its cursor or daily usage.

The dashboard pins one atlas snapshot. [Atlas](../src/constellation_insights/storage/store.py) opens independent groups in a bounded thread pool and uses xarray `load_async()` for the variables in each. The small weekly groups are cached only for that reader. A complete week of each orbit field fits in one chunk. The archive stays partitioned by day or month. [Lake](../src/constellation_insights/storage/lake.py) pins one snapshot per owner, prunes partitions, reads filter columns once and retrieves the selected rows of requested columns. Multiple selections share the same pins and worker limit.

To repeat the **Analysis → Icechunk read performance** comparison from the host:

```sh
POLARIS_URL=http://localhost:8181 S3_ENDPOINT=http://localhost:9100 \
  uv run --locked --env-file ../lakehouse/k8s/.env.reader python -m constellation_insights.publishing.benchmark
CONSTELLATION_INSIGHTS_STORAGE=local uv run --locked python -m constellation_insights.publishing.benchmark
```

The benchmark alternates serial and parallel order for five trials each, opens fresh sessions on one snapshot, materializes the seven core overview groups and checks xarray equality. It reports median milliseconds and the ratio of medians. It excludes initial catalog access, rendering and comparison. Icechunk and OS caches may be warm; local samples can have different row counts from live data. Set `CONSTELLATION_INSIGHTS_READ_WORKERS` from 1 (serial) to 32 (default 4). The comparison uses four workers if set to one. **Full archive** also times your selected rows separately from the size estimate.
