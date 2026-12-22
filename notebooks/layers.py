import marimo

__generated_with = "0.25.2"
app = marimo.App(
    css_file="orbital.css",
    width="full",
    app_title="Layer workshop · Constellation Insights",
)


@app.cell
def _():
    import marimo as mo

    from constellation_insights.config.catalog import STUDIES
    from constellation_insights.storage.live import watch_snapshots
    from constellation_insights.ui import plots

    return watch_snapshots, STUDIES, mo, plots


@app.cell
def _(watch_snapshots):
    read_snapshot, refresh = watch_snapshots()
    refresh
    return read_snapshot, refresh


@app.cell
def _(read_snapshot):
    atlas = read_snapshot()
    return (atlas,)


@app.cell
def _(STUDIES, mo):
    choices = mo.ui.multiselect(
        options=list(STUDIES), value=["weather", "lightning", "fire"], label="Layers"
    )
    layout = mo.ui.radio(["globe", "tiles"], value="globe", inline=True)
    satellites = mo.ui.checkbox(label="Include satellites")
    mo.hstack([choices, layout, satellites], align="center")
    return choices, layout, satellites


@app.cell
def _(atlas, mo, plots, satellites):
    _groups = list(plots.constellations_in(atlas.read("orbits")))
    constellations = mo.ui.multiselect(
        options=_groups, value=_groups, label="Constellations"
    )
    constellations if satellites.value else None
    return (constellations,)


@app.cell
def _(atlas, mo):
    _options = {f"{p['name']} · v{p['version']}": p["key"] for p in atlas.products()}
    products = (
        mo.ui.multiselect(options=_options, label="Derived products")
        if _options
        else None
    )
    products
    return (products,)


@app.cell
def _(atlas, choices, constellations, layout, mo, plots, products, satellites):
    _layers = (
        [plots.product_layer(atlas, key) for key in products.value]
        if products is not None
        else []
    )
    mo.stop(not choices.value and not _layers, mo.md("Choose at least one layer."))
    composite = plots.replay(
        atlas,
        [*choices.value, *_layers],
        view=layout.value,
        constellations=(constellations.value or None) if satellites.value else None,
    )
    composite
    return (composite,)


if __name__ == "__main__":
    app.run()
