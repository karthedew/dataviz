# Observations near volcanoes

[The regional sample](../../data/volcano_events.json) covers 9 December 2026
at 04:00 UTC through 16 December 2026 at 04:00 UTC, excluding the first instant
and including the last. Each point lies within **50 km** of at least one of the
seven [catalog centers](../../data/volcanoes.json). Distances are horizontal
great-circle distances on a 6,371 km sphere. The Hawaiʻi search areas overlap.
All 406 Hawaiʻi thermal pixels fall in both circles, so adding per-site counts
would double-count observations. Proximity alone cannot establish a volcanic cause.

## Sources

- **430 thermal pixels** from the [NASA FIRMS NOAA-20 VIIRS seven-day CSV](https://firms.modaps.eosdis.nasa.gov/data/active_fire/noaa-20-viirs-c2/csv/J1_VIIRS_C2_Global_7d.csv).
  The [375 m product](https://firms.modaps.eosdis.nasa.gov/content/descriptions/FIRMS_VIIRS_Firehotspots.html)
  reports pixel centers and fire radiative power in MW. Keep every distinct
  acquisition time and center with positive power and nominal or high confidence.
  This retains neighboring pixels in the same overpass. A pixel count cannot
  be interpreted as a count of eruptions or separate heat sources.
  The global file available at refresh extended through 03:40 UTC on 16 December.
  The final 20 minutes and gaps between satellite passes have no implied coverage.
- **90 earthquakes** from the [USGS FDSN event service](https://earthquake.usgs.gov/fdsnws/event/1/).
  A separate `eventtype=earthquake` query per center used `maxradiuskm=50` with
  no magnitude threshold. The queries returned 141 rows before deduplication by
  event ID. Of the 90 distinct events, 84 have magnitudes below 2.5. Each record
  preserves the event link and [reported depth in km](https://earthquake.usgs.gov/earthquakes/feed/v1.0/geojson.php).
  [Negative depths](https://www.usgs.gov/faqs/what-does-it-mean-earthquake-occurred-a-depth-0-km-how-can-earthquake-have-a-negative-depth)
  can reflect the network's reference level or location uncertainty. The USGS can
  revise magnitudes, depths and positions.

## Refresh

Run from the repository root after updating the volcano catalog. The script
reads the dates and coordinates from the catalog and replaces the JSON only
after both sources return usable data.

```sh
uv run scripts/observations/volcano_events.py
```

Use `--catalog` and `--output` for a separate preview. The NASA feed rolls forward.
To reuse an earlier download, pass `--firms-csv /path/to/J1_VIIRS_C2_Global_7d.csv`.
The script checks that global observations extend to within six hours of both
window boundaries. This catches stale downloads without guaranteeing uninterrupted
coverage. For exact replay, retain the saved JSON or pin its Icechunk snapshot.
