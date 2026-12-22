# Constellation Insights in marimo Studio

Each phenomenology notebook has three named Studio views. They share one
reactive Python graph and one Icechunk snapshot. To serve Lightning locally,
run this from the repository root.

```sh
uv run --locked marimo run notebooks/lightning.py --headless --host 127.0.0.1 --port 8777 --no-sandbox
```

| Studio view | What to use it for |
| --- | --- |
| [Observations](http://127.0.0.1:8777/observations/) | Inspect individual readings, adjust the sample, compare charts and explore events. This is the default view. |
| [Briefing](http://127.0.0.1:8777/briefing/) | Show highlights from the selection. |
| [Bulletin](http://127.0.0.1:8777/bulletin/) | Read a written account of the selected data and its limitations. |

Expand **Notebook inputs** to change the Python selection where available.
Volcanology offers a summit and radius. On an unpinned repository, the refresh
control checks for new Icechunk publications. Opening another server URL
starts a separate session with its own controls. Use the view links inside
the figure to keep working with the same notebook output.

## Preview startup

Use the project's locked Python environment for the local preview. The
command above omits `--watch`. If a preview stays on its loading screen
after a code change, stop that preview, start a fresh process with the
command above and reload the Studio URL. New Icechunk publications still
reach the notebook through **Notebook inputs** without file watching.

The first visit initializes the sample store if needed. Studio then runs the
notebook and serves the figure, including the other studies and map assets,
as a session-specific HTML file. Open the named Studio URL when sharing a
view. The generated file URL expires when the projection closes.
For server diagnostics, insert `--log-level debug` immediately after
`marimo` in the command above.

## Reuse the views

New single-feed studies can use [the shared notebook](../phenomenology.py).
The study key comes from the [phenomenology registry](../../phenomenologies).
For example, to open the shared notebook in the editor with Weather selected,
run `uv run --locked marimo edit notebooks/phenomenology.py -- --study=weather`.

For a specialized workflow, build a `dashboard` figure from the selected
observations and expose three named outputs in one final cell.

```python
from constellation_insights.ui.studio import studio_views

observations_view, briefing, bulletin = studio_views(dashboard)
```

[The helper](../../src/constellation_insights/ui/studio.py) changes the initial view while
retaining the same data and snapshot. The small Studio projects here bind
the outputs and notebook controls using `<marimo-output>`. Keep map, chart
and report behavior in the [shared assets](../../src/constellation_insights/assets).
Earthquakes also keeps its existing [Story](earthquake/story) projection.
The former Studio `/presentation/` path is now `/briefing/`. Saved figure links
with `view=presentation` still open Briefing, and the Python `presentation`
output remains an alias of `briefing`.

The [Constellation view](overview/atlas) has its own Studio project.
[Analysis](../analysis.py) opens as a regular editable notebook.

## Verify a change

```sh
uv run --locked marimo-studio validate --target notebooks/lightning.py --level runtime
uv run --locked marimo-studio view build briefing --profile production --target notebooks/lightning.py
uv run --locked pytest tests/test_studio.py
```
