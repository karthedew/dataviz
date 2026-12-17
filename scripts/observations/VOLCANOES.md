# USGS volcano notices

`data/volcanoes.json` covers **9 December 2026 at 04:00 UTC through
16 December at 04:00 UTC**, excluding the end time. Seven sites appear in
15 distinct publications from the [USGS Hazard Notification System (HANS)](https://volcanoes.usgs.gov/hans-public/).
Three regional publications each mention two selected sites, giving 18 rows.

| Site | Site reports | Regional reports | What the observatory reported |
| --- | ---: | ---: | --- |
| Kīlauea | 11 | 1 | [Episode 58](https://volcanoes.usgs.gov/hans-public/notice/DOI-USGS-HVO-2026-12-14T18:13:50+00:00) lasted 5 hours and 58 minutes. |
| Mauna Loa | 0 | 1 | [HVO](https://volcanoes.usgs.gov/hans-public/notice/DOI-USGS-HVO-2026-12-15T22:52:12+00:00) found no apparent effect on either volcano from a magnitude 3.9 earthquake. |
| Great Sitkin | 1 | 0 | [AVO](https://volcanoes.usgs.gov/hans-public/notice/DOI-USGS-AVO-2026-12-11T19:31:12+00:00) used satellite radar to observe slow growth of the summit lava dome. |
| Mount St. Helens and Mount Rainier | 0 | 1 each | [CVO](https://volcanoes.usgs.gov/hans-public/notice/DOI-USGS-CVO-2026-12-11T20:08:29+00:00) reported small earthquakes and otherwise normal background activity. |
| Lassen Volcanic Center and Long Valley Caldera | 0 | 1 each | [CalVO](https://volcanoes.usgs.gov/hans-public/notice/DOI-USGS-CALVO-2026-12-15T16:21:06+00:00) reported normal conditions across its monitored regions, including Lassen and the broader Long Valley region. |

## Interpreting the time axis

Each row is a publication linked to a site. Count unique `notice_id` values
to count publications. An eruption can generate several notices, and routine
monitoring updates can report quiet conditions. A gap means the sample
contains no matching publication for that period.

The clock uses the archive's `sentUnixtime` field. For example, the
[first activity notice for episode 58](https://volcanoes.usgs.gov/hans-public/notice/DOI-USGS-HVO-2026-12-14T08:25:41+00:00)
appears at 08:52:42 UTC on 14 December, roughly 28 minutes after fountaining
began. The time embedded in a HANS identifier can differ from publication time.
The historical alert and aviation color fields come from the notice section.
Unassigned values are null. Consult [USGS Volcano Hazards](https://www.usgs.gov/programs/VHP)
for current conditions.

## Rebuild the sample

Run from the project root with network access.

```sh
uv run scripts/observations/volcanoes.py --end 2026-12-16T04:00:00Z
```

The script reads the [USGS catalog](https://volcanoes.usgs.gov/hans-public/api/volcano/getUSVolcanoes)
for coordinates, elevation in meters and observatory codes. To add a site,
map its volcano number to a unique slug in `SITES`. The [HANS archive search](https://volcanoes.usgs.gov/hans-public/api/search/)
returns published notices and sometimes an aviation version with the same
identifier. The adapter keeps the main publication and reads the
[individual sections](https://volcanoes.usgs.gov/hans-public/api/notice/).
An exact HANS volcano code gives a site report. An unassigned or Cascades-wide
section must name the site in its summary to count as regional coverage.
Matching is limited to the site's observatory. This selection can miss
mentions written using other names.

The bundled file contains edited headlines and summaries marked `reviewed`.
The adapter preserves those two fields for a matching site and notice ID
in the bundled file. For new notices it uses the observatory, report type and
a shortened plain-text synopsis. Each row links directly to the full notice.

Omit `--end` for the latest seven days ending at the last whole UTC hour.
Use `--output /tmp/volcanoes.json` to inspect a different week without
replacing the bundled file. The adapter only writes JSON. Keep companion
earthquake and thermal observations aligned to the same sites and UTC window.
