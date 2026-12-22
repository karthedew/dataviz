# Publish a derived product

A product is an xarray dataset published alongside its inputs in Icechunk. A manifest determines which science dashboards show it under **Products**. Pages read the catalog from their pinned snapshot. Overview has no product menu.

## Add a summary without writing Python

Save the following as `algorithms/lightning_peak/algorithm.toml` to show the highest sampled flash energy per six hours on both Lightning and Weather.

```toml
id = "lightning_peak"
version = "1.0.0"
name = "Peak flash energy"
description = "Highest GLM energy in each six-hour interval of the sparse weekly sample."
kind = "series"
pages = ["lightning", "weather"]
entrypoint = "constellation_insights.publishing.aggregations:compute"

[inputs]
observations = "observations/lightning"
clock = "orbits"

[parameters]
hours = 6
closed = "left"
statistic = "max"
```

From the repository root, validate the definitions, try the computation in an unpublished session and then publish on the current observations. These commands use an initialized repository and require no new provider downloads.

```sh
uv run --locked constellation-insights validate
uv run --locked constellation-insights derive --dry-run
uv run --locked constellation-insights derive
```

After the server picks up the new snapshot, open **Products** and select **Peak flash energy**. Use **Load new data** if you are interacting with the old snapshot. **Analyze** opens the series in marimo on the local server.

- Use a lowercase identifier starting with a letter. Digits and underscores are allowed after the first character. Each `id@major.minor.patch` must be unique. To compare two versions, keep their manifests in separate subdirectories.
- Choose one or more pages from `weather`, `lightning`, `fire`, `earthquake`, `space_weather` and `volcanology`. Each input maps an argument name to a [source group](../README.md#read-and-combine-data). Products with missing inputs are omitted from the publication.
- The [shared aggregation](../src/constellation_insights/publishing/aggregations.py) uses bins aligned to the start of the orbital clock. Choose a positive integer number of hours that divides 168. Use `closed = "left"` for [start, end) or `"right"` for (start, end]. Match the observation feed's cutoff convention.
- Supported statistics include `min`, `max`, `mean` and `median`. [Below](weather_freezing/algorithm.toml) uses a numeric threshold and reports a percentage. [Unique notices](volcano_notices/algorithm.toml) counts distinct report URLs across volcanoes.
- Set `platform = "GOES-19"` in the parameters to use the readings of one platform. A feed can hold two satellites that see different ground or measure a different field, and one number across both would describe neither. The name has to match the label in the records. Intervals without that platform stay empty. [Flash rate](lightning_rate/algorithm.toml) is an example. Copy it for another satellite.
- Set `fewest = 30` to leave an interval blank when it holds fewer readings. [Solar wind speed](space_weather_wind/algorithm.toml) asks for half of the 60 minutes in an hour.

## Add a storm detector or a custom series

Copy [storm_detection](storm_detection/) to a sibling directory, then change the identifier or version. Its [manifest](storm_detection/algorithm.toml) declares the input and clustering parameters. To change only the distance, time gap or minimum flash count, edit those parameters. To replace the algorithm, edit the copied [compute.py](storm_detection/compute.py).

Omit `entrypoint` to load the local `compute.py`. Implement `compute(inputs, parameters)` with a dictionary of named xarray datasets and a dictionary of parameters. Return one xarray dataset. The [publisher](../src/constellation_insights/publishing/products.py) checks the result before the commit.

| Kind | Output expected by the viewer |
| --- | --- |
| `series` | Ordered, regularly spaced UTC `datetime64` interval starts on `time`, with numeric `value` and nonnegative integer `count` along that axis. Retain empty bins with zero count and NaN value. Include `source`, `variable` and `unit` attributes. Set `parameters.hours` to the bin width so replay reveals values at the close of each interval. |
| `storms` | Include `lightning` in `pages` and `flashes = "storms"` in `inputs`. Return selected flashes along `obs` with unique zero-based `source_obs` indices into the input, unchanged time, value, label, latitude and longitude, and a `storm` ID per flash. Preserve the source attributes. Replace `attrs["storms"]` with the matching group catalog as in the example. Each entry has an ID, title, center and offset-aware start and exclusive end. |

The sample detector uses the regions of the storm replay: four saved cases of one hour and, in a live publication, recent ones of 20 minutes or less. It can split a moving storm or group distinct nearby cells. Validate any new method against suitable continuous observations before interpreting these groups as storm tracks.

## Use products in any notebook

```python
from constellation_insights.ui import plots
from constellation_insights.storage.store import Atlas

atlas = Atlas()
available = atlas.products("lightning")
clusters = atlas.derived("storm_detection", version="1.0.0")
provenance = clusters.attrs["product"]
storm_figure = plots.storm_replay(atlas, data=clusters)
energy = plots.product_layer(atlas, "lightning_energy@1.0.0")
comparison = plots.replay(atlas, ["weather", "lightning", energy])
```

Display a figure as the last expression of a marimo cell. For reproducibility, pass an explicit `snapshot` to `Atlas` and select the product version. An unversioned ID returns the highest published numeric version. [The layer workshop](../notebooks/layers.py) demonstrates interactive composition.

## Publication and scheduling

`constellation-insights refresh` and `constellation-insights ingest` publish source groups, the product catalog and `derived/<id>/<version>` outputs together. A failed calculation leaves the previous snapshot available. Run `constellation-insights derive` or `constellation_insights.publishing.jobs.derive()` to update products alone. An unchanged publication reuses its snapshot.

The catalog records the manifest, input checksums and the hash of the entrypoint file. Bump the version when changing imported helpers because the publisher does not hash dependencies. Removing a recipe drops it from the next publication. Older snapshots keep their products. The `--algorithms` option replaces the entire registry for the run. Only use trusted directories because the publisher executes Python, including during a derive dry run. Readers load stored arrays without executing recipe code.
