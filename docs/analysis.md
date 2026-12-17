# Editable analysis

Open **Analysis** on the constellation view to explore the current Icechunk
snapshot. On a science dashboard, choose **Analysis** to carry a selection into
the same [marimo notebook](../notebooks/analysis.py). The dashboard server runs
this notebook with reactive controls. Python source editing runs in a separate
local process.

## Open an editor

The simplest option is to expand **Start a separate editor from the terminal**
in Analysis. Run the generated command from the checkout. It pins the selected
snapshot and reproduces the current controls.

To keep one editor available for repeated investigations, start it in one
terminal and the dashboard server in another, both from the same checkout.
Use the same `DATAVIZ_STORE` in both processes if you changed the default.

```sh
MARIMO_STUDIO_EDIT_ROOT=marimo uv run --locked marimo edit --headless \
  --host 127.0.0.1 --port 8776 notebooks/analysis.py
```

```sh
DATAVIZ_EDITOR_PORT=8776 uv run --locked dataviz serve --port 8775
```

Open the editor's private launch link from the first terminal once to sign in.
Return to [Analysis](http://127.0.0.1:8775/analysis/) and choose **Edit this
selection in marimo**. If the sign-in page opened first, reopen the selection
link after signing in. The dashboard link contains the selection and the
snapshot ID. The editor authenticates separately.

The editor can run Python and save changes to the notebook source. Keep it
bound to loopback. Keep its token private and out of version control. For a
headless launch with a pre-generated token, add
`--token-password-file .local/analysis-editor-token` to the editor command.
The preview uses an owner-readable file at that ignored path. On macOS,
`pbcopy < .local/analysis-editor-token` copies it for the sign-in form.
Stop the editor to end access. Restart it with a fresh token to rotate it.

## Compare a storm with other sources

1. Choose a thunderstorm on Lightning and open **Analyze**. The primary dataset
   contains only the tagged flashes from that case or versioned cluster.
2. Under **Additional datasets**, choose published Icechunk groups. Storms
   start with the observing satellite's orbit and simultaneous weather reports.
   Volcanology starts with the companion measurement around the summit and
   notices for that volcano. Use the body selector to narrow orbit, station
   inventory and operational records.
3. Inspect **Connected data**. Each time window includes the start and excludes
   the end in UTC. Static inventories have no time filter. Only scalar
   observation groups with a single unit are aggregated in `aligned`. Different
   units and sample counts remain separate. The minimum threshold applies only
   to the primary measurement. Co-occurrence in time alone does not imply
   spatial proximity.
4. Add a cell in the editor. For a storm with weather data selected, this
   example summarizes each station separately.

```python
weather = datasets["observations/weather"].to_dataframe()
weather.groupby("label")["value"].agg(["count", "min", "median", "max"])
```

The editable cells expose `selected` as the primary xarray dataset, `datasets`
as the additional groups on their own axes, and `aligned` as a UTC-indexed
data frame. Edit `summary` for a custom aggregation and `model` for a different
baseline. The plot and export use the columns `value`, `count`, `trend`
and `residual` in `results`.

In **Space weather**, choose an event on the solar disk to load its catalog
entry alongside the GOES flux series. The flare selection filters the event
catalog. The flux series still represents the full disk during the chosen
time window. A linked `sunspot` report matches the exact active region and
report time, which can fall outside the UTC day of the flare.

For a separate query, use the same read-only `atlas` in a new cell.
`atlas.bodies()` lists the bodies and instruments. `atlas.sources("lightning")`
opens the declared inputs. `atlas.read("orbits")` returns the full satellite
tracks. `atlas.health("60133")` and `atlas.calibration("60133", "GLM")`
return operational readings when published. The bundled sample contains no
operational telemetry.
