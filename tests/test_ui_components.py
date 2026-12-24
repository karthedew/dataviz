"""Notebook widgets accept scientists' tables as well as project selections."""

from types import SimpleNamespace

import numpy as np
import pandas as pd
import pytest

import constellation_insights as ci


@pytest.mark.parametrize("source", ["mapping", "frame", "selection"])
def test_same_widgets_for_each_source(source):
    columns = {"power": [1, 2, 3, 5], "platform": ["A", "A", "B", "B"]}
    frame = pd.DataFrame(columns, index=[10, 20, 30, 40])
    data = {
        "mapping": columns,
        "frame": frame,
        "selection": SimpleNamespace(rows=frame, units={"power": "W"}),
    }[source]
    chart = ci.ui.hist(data, id="distribution", title="Power", x="power", bin=2)
    assert chart.counts == (1, 2, 1)
    assert chart.edges == (0, 2, 4, 6)
    count = ci.ui.metric(data, id="total", label="Samples", stat="count")
    assert count.text == "4"
    for stat, text in [("min", "1"), ("median", "2.5"), ("max", "5")]:
        metric = ci.ui.metric(
            data, id=stat, label=stat, stat=stat, field="power", unit="W"
        )
        assert metric.text == text
        assert str(metric) == f"{text} W"
    html = ci.ui.dashboard("Power", chart, metrics={count.label: count}).text
    assert chart._repr_html_() in html
    assert "<dt>Samples</dt><dd>4</dd>" in html


def test_numeric_inputs_and_empty_columns():
    single = ci.ui.hist({"x": [1.7]}, id="h", title="Power", x="x", bin=0.1)
    assert single.counts == (1,)
    chart = ci.ui.hist(
        {"x": np.array([0.1, 1, 10])},
        id="distribution",
        title="Power",
        x="x",
        bin=1,
        xscale="log",
    )
    assert chart.edges == pytest.approx((0.1, 1, 10, 100))
    assert chart.counts == (1, 1, 1)
    for data in ({"x": []}, pd.DataFrame(columns=["x"])):
        empty = ci.ui.hist(data, id="h", title="Power", x="x", bin=1)
        assert "No measurements" in empty._repr_html_()
        missing = ci.ui.metric(
            data, id="m", label="Max", stat="max", field="x", unit="W"
        )
        assert (missing.text, missing.unit) == ("Unavailable", "")


def test_metric_preserves_missing_value_behavior_and_escapes_markup():
    data = pd.DataFrame({"x": pd.Series([1, None, 5], dtype="Int64")})
    result = ci.ui.metric(
        data, id="m", label="<median>", stat="median", field="x", unit="<W>"
    )
    assert result.text == "3"
    assert (
        result._repr_html_() == "<dl><dt>&lt;median&gt;</dt><dd>3 &lt;W&gt;</dd></dl>"
    )
    assert result._repr_html_() in ci.ui.dashboard("Statistics", result).text
    chart = ci.ui.hist(data, id="h", title="X", x="x", bin=1)
    assert (sum(chart.counts), chart.missing) == (2, 1)
    assert "Missing values not shown: 1" in chart._repr_html_()
    same = ci.ui.hist({"x": [1, None, 5]}, id="h", title="X", x="x", bin=1)
    assert same == chart
    for bad in (float("inf"), "text"):
        with pytest.raises(ValueError):
            ci.ui.hist({"x": [1, bad]}, id="h", title="X", x="x", bin=1)


def test_unit_aware_selections_keep_their_measurement_constraints():
    selected = SimpleNamespace(
        rows=pd.DataFrame({"power": [2], "other": [4]}), units={"power": "W"}
    )
    with pytest.raises(ValueError, match="field and unit"):
        ci.ui.metric(
            selected, id="peak", label="Peak", stat="max", field="power", unit="MW"
        )
    with pytest.raises(ValueError, match="Unknown measurement"):
        ci.ui.hist(selected, id="h", title="Other", x="other", bin=1)


@pytest.mark.parametrize(
    "data, message",
    [
        ({"a": [1]}, "Unknown measurement"),
        ({"x": [1], "y": [2, 3]}, "same length"),
        ({"x": 5}, "sequence"),
        ({"x": "5"}, "sequence"),
        ({"x": ["bad"]}, "numeric column"),
        ({"x": [[1], [2]]}, "numeric column"),
    ],
)
def test_invalid_columns_fail_clearly(data, message):
    with pytest.raises(ValueError, match=message):
        ci.ui.hist(data, id="h", title="X", x="x", bin=1)
    with pytest.raises(ValueError, match=message):
        ci.ui.metric(data, id="m", label="Max", stat="max", field="x")
