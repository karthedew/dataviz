# Observation snapshots

The five files under `data/samples/` contain **19,757 observations** for the replay
window from **9 December 2026 at 04:00 UTC through 16 December 2026 at 04:00 UTC**.
Each row retains the observation time and, where applicable, its geographic location.
Counts depend on the sampling method and source availability. Comparing counts across
notebooks cannot establish how often one phenomenon occurred relative to another.

| Sample | Rows | Provider and selection |
| --- | ---: | --- |
| Weather | 7,696 | [Iowa Environmental Mesonet](https://mesonet.agron.iastate.edu/request/download.phtml) routine METAR reports from [140 selected airports](weather.py). Keep the latest valid temperature in °C for each station in each three-hour interval. Labels use ICAO station codes. Each interval in this sample includes 130–140 stations. |
| Lightning | 6,019 | [NOAA GOES-19 GLM Level 2](https://www.ncei.noaa.gov/access/metadata/landing-page/bin/iso?id=gov.noaa.ncdc%3AC01527%3Bview%3Diso) via [AWS Open Data](https://registry.opendata.aws/noaa-goes/). Read a 20-second product every three hours and one more ten minutes before the cutoff, where available. Keep up to 110 good-quality flashes with positive energy per product, evenly spaced by record index. Each point gives the flash centroid, first event time and radiant energy measured at the sensor in femtojoules. The first event can slightly precede the product start time. |
| Fire & Thermal Anomalies | 4,974 | [NASA LANCE FIRMS](https://firms.modaps.eosdis.nasa.gov/content/active_fire/) NOAA-20 VIIRS 375 m near-real-time detections. For each 5° cell in each six-hour interval, keep the nominal or high-confidence detection with the greatest positive fire radiative power in MW. [Thermal anomalies](https://firms.modaps.eosdis.nasa.gov/content/descriptions/FIRMS_VIIRS_Firehotspots.html) can include volcanoes or industrial activity. |
| Earthquakes | 397 | [USGS seven-day summary](https://earthquake.usgs.gov/earthquakes/feed/v1.0/geojson.php). Include global epicenters of events classified as earthquakes with magnitude ≥2.5. Values reflect the reporting agency's magnitude scale and can be revised. |
| Space weather | 671 | [NOAA Space Weather Prediction Center](https://services.swpc.noaa.gov/json/goes/primary/) primary GOES XRS, GOES-18 in this sample. Select the highest positive one-minute flux in each 15-minute interval in the 0.1–0.8 nm band. Store that reading in µW/m² with its original timestamp, omit empty intervals and leave terrestrial coordinates null. |

Lightning, fire and space weather rows carry a `platform` field for linking observations
to the [satellite replay](../orbits/README.md). Weather and fire intervals end at the
cutoff and include their right endpoint. The earthquake window follows the same rule.
Lightning and X-ray samples include the window start and exclude the cutoff.

### Earthquake depths

The [USGS adapter](earthquake.py) retains the event link and the third GeoJSON
coordinate, reported depth in kilometers. The original weekly sample omitted both.
For the bundled week, 396 observations matched the [USGS catalog query](https://earthquake.usgs.gov/fdsnws/event/1/query?format=geojson&starttime=2026-12-09T04%3A00%3A00&endtime=2026-12-16T04%3A00%3A00&eventtype=earthquake&minmagnitude=2.5)
by exact UTC origin time, latitude, longitude and magnitude. The final match used
the Alaska network's archived origin for [event us7000u6fv](https://earthquake.usgs.gov/fdsnws/event/1/query?eventid=us7000u6fv&format=geojson&includesuperseded=true)
at 00:30:26.604 UTC on December 16, reported at 5 km depth. The preferred origin
has since changed. All 397 original observations retain their original values.

Two reported depths are negative. The [USGS explanation](https://www.usgs.gov/faqs/what-does-it-mean-earthquake-occurred-a-depth-0-km-how-can-earthquake-have-a-negative-depth)
describes how reference levels and location uncertainty affect shallow depths.

### Other observations

The separate `data/stations.json` inventory locates 75 [Global Seismograph Network IU](https://doi.org/10.7914/SN/IU)
sites operated by the USGS Albuquerque Seismological Laboratory. Coordinates come from the
[EarthScope FDSN station service](https://service.earthscope.org/fdsnws/station/1/).
The inventory describes sites. It gives no telemetry status or attribution of a particular
earthquake to an individual station.

Volcanology additionally uses [USGS publications and a volcano catalog](VOLCANOES.md)
and [regional thermal and earthquake data](VOLCANO_EVENTS.md). These share the
replay cutoff and are stored in separate Icechunk groups.

## Refresh

Run these commands from the project root. The scripts use public HTTPS endpoints
and isolated dependencies installed by uv. The time-based scripts default to the most
recent UTC hour. Pass the same offset-aware whole hour to `--end` to align the windows
even if the downloads cross an hour boundary.

```sh
end=$(date -u +%Y-%m-%dT%H:00:00Z)
uv run scripts/observations/refresh.py --end "$end"
uv run scripts/orbits/refresh.py --end "$end"
uv run scripts/observations/volcanoes.py --end "$end"
uv run scripts/observations/volcano_events.py
uv run constellation-insights ingest
```

**The cutoff cannot backfill rolling feeds.** The NASA FIRMS, USGS and NOAA X-ray
adapters filter the observations still available in their current seven-day feeds.
An older cutoff can yield partial or empty results. Preserve the source JSON or pin
an [Icechunk snapshot](../../README.md#refresh-or-pin-a-snapshot) for exact reproduction.

The observation refresh checks that each requested feed yields data and can be encoded
as JSON before replacing files under `data/`. Only the ingest command publishes them
to Icechunk. To preview selected feeds without changing the project data, use

```sh
uv run scripts/observations/refresh.py --only weather stations --output /tmp/constellation-insights-preview
```
