# One hour of South American lightning

`data/storms.json` holds **4,246 flashes** observed by NOAA GOES-19 on
15 December 2026, from 07:00 UTC up to but excluding 08:00 UTC. All four
regions recorded at least one flash in every minute of the hour.

| Region | ID | Center (latitude, longitude) | Flashes | Range per minute |
| --- | --- | --- | ---: | ---: |
| Cochabamba, Bolivia | `cochabamba` | −17.3°, −65.1° | 2,342 | 24–52 |
| Gran Chaco, Paraguay | `chaco` | −21.4°, −60.1° | 792 | 6–22 |
| Paraná, Brazil | `parana` | −24.9°, −50.7° | 603 | 4–19 |
| Amazonas, Brazil | `amazonas` | −8.1°, −61.7° | 509 | 1–15 |

The weekly overview helped identify four active clusters. Each study window extends
0.7° north, south, east and west of its fixed center. A region may contain
several storm cells. Moving cells can enter or leave the window, changing the
count. The place names identify the vicinity of each center. The windows can
cross administrative boundaries.

## Observations and selection

The [NOAA Level 2 GLM product](https://www.ncei.noaa.gov/metadata/geoportal/rest/metadata/item/gov.noaa.ncdc%3AC01527/html)
reports the optical flash centroid and radiant energy. A flash can occur within
a cloud. Its centroid does not identify a ground strike. The displayed energy
measures light received by the sensor, in femtojoules.

The downloader reads the [NOAA public archive](https://registry.opendata.aws/noaa-goes/)
under `s3://noaa-goes19/GLM-L2-LCFA/2026/349/`. It requires all 180 consecutive
20-second products from the hour and the first product from 08:00. The extra
file captures flashes whose first event occurred just before the hour ended.
The shared decoder in `lightning.py` unpacks NetCDF values, keeps flashes with
`flash_quality_flag == 0`, positive energy and valid coordinates, and applies
the time window to the first event. It records coordinates to five decimal
places and converts joules to femtojoules. Every qualifying flash with its
centroid in a study window is retained. There is no cap per product.

Each entry in `storms` supplies an ID, title, center as `[latitude, longitude]`,
and the shared UTC start and end. Each row in `records` includes the matching
`storm` ID and the standard observation fields. Rows are sorted by UTC time.
The label includes the source flash ID, which may repeat across files.

## Regenerate the snapshot

Run from the repository root with network access.

```sh
uv run scripts/observations/storms.py
```

This command selects the fixed historical hour independently of the rolling weekly
refresh. It overwrites `data/storms.json` after decoding the products and checking
that all regions contain flashes. It leaves the Icechunk repository unchanged.
