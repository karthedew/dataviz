# Offline GeoNames index

The map, globe and Python notebooks read the same
[place index](../../src/constellation_insights/assets/places.json).
It contains cities and capitals from [GeoNames](https://www.geonames.org/),
adapted under [CC BY 4.0](https://creativecommons.org/licenses/by/4.0/).
Keep the linked credit in redistributed maps and exports.

## Refresh the snapshot

From the project root, download the three official files into a fresh directory.
Keep that directory to reproduce the exact same build later. GeoNames
[updates the source files](https://www.geonames.org/export/) regularly.

```sh
snapshot=$(mktemp -d)
curl --fail --show-error --location --output-dir "$snapshot" --remote-name-all \
  https://download.geonames.org/export/dump/cities15000.zip \
  https://download.geonames.org/export/dump/countryInfo.txt \
  https://download.geonames.org/export/dump/admin1CodesASCII.txt
python3 scripts/geography/build.py "$snapshot"
uv run --locked pytest -q tests/test_places.py
node --test tests/places.test.cjs
```

The builder reads local files only. For a comparison build, use
`--output "$snapshot/places.json"` and compare it to the committed index.
The JSON metadata records the date of the cities archive member and the SHA-256
of each input. The source date is independent of the scientific replay clock.

## What the index contains

GeoNames [documents the source columns](https://download.geonames.org/export/dump/readme.txt).
The `cities15000` extract covers populated places above its population cutoff
and capitals. It has no street-address index. Population helps rank matches.
City coordinates are representative points in WGS84 degrees.

The builder combines country and first-level administrative names with city
records, excludes records explicitly marked as duplicates and retains a compact
set of fields. It sorts by descending population, breaking ties by GeoNames ID.
Each city row contains a numeric GeoNames ID, name, latitude, longitude,
population, region key, national capital flag and optional ASCII spelling.
The region key joins the country and admin codes with a dot, such as `US.CO`.
A blank region name means the source has no matching administrative name.

## Notebook example

```python
import constellation_insights as ci

denver = ci.places.search("Denver, Colorado")
candidates = ci.places.suggest("Springfield")
point = ci.places.search("39.73915, -104.9847")

# observations is an xarray Dataset with aligned one-dimensional lat and lon.
if denver is not None:
    nearby = ci.places.within(observations, denver, radius_km=100)
```

Use `ci.places.get(denver.id)` to look up a known city. Save the actual
coordinates with an analysis so it remains reproducible across index updates.
Radius selection uses a spherical great-circle distance, ignores elevation and
depth, and retains observation order and identifiers. The returned
`distance_km` coordinate gives the distance to the selected point. Missing or
out-of-range latitude and longitude values are excluded.
