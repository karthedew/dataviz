"""Replay-aligned products from sampled observations and observatory reports."""

import numpy as np
import pandas as pd
import xarray as xr


def compute(inputs: dict[str, xr.Dataset], parameters: dict) -> xr.Dataset:
    """Summarize the published sample, retaining both counts and coverage gaps."""
    return _summarize(inputs["observations"], inputs["clock"], **parameters)


def _summarize(
    observations: xr.Dataset,
    clock: xr.Dataset,
    *,
    hours: int,
    closed: str,
    statistic: str,
    threshold: float | None = None,
) -> xr.Dataset:
    if type(hours) is not int or hours <= 0:
        raise ValueError("hours must be a positive integer")
    if closed not in ("left", "right"):
        raise ValueError("closed must be left or right")
    if statistic != "below" and threshold is not None:
        raise ValueError("threshold applies only to the below statistic")

    start, end = clock.time.values[[0, -1]]
    width = np.timedelta64(hours, "h")
    if end <= start or (end - start) % width:
        raise ValueError("The replay window must contain whole intervals")
    edges = np.arange(start, end + width, width)
    # METAR and FIRMS intervals include the cutoff. GLM and X-ray intervals
    # include the start. Keep samples exactly on a boundary in their source bin.
    side = "left" if closed == "right" else "right"
    bins = np.searchsorted(edges, observations.time.values, side=side) - 1
    index = pd.RangeIndex(len(edges) - 1)

    if statistic == "unique_notices":
        # HANS regional bulletins generate a separate row for each summit.
        readings = pd.Series(observations.url.values)
        reduction = "nunique"
        variable, unit = "Distinct USGS notices", "notices"
        source = observations.attrs.get("agency", "USGS")
    else:
        readings = pd.Series(observations.value.values)
        source = observations.attrs["agency"]
        if statistic == "below":
            if type(threshold) not in (int, float) or not np.isfinite(threshold):
                raise ValueError("below requires a finite threshold")
            readings = 100.0 * (readings < threshold)
            reduction = "mean"
            variable = f"Reports below {threshold:g} {observations.attrs['unit']}"
            unit = "%"
        elif statistic in ("median", "mean", "max", "min"):
            reduction = statistic
            variable = f"{statistic.title()} · {observations.attrs['variable']}"
            unit = observations.attrs["unit"]
        else:
            raise ValueError(f"Unknown statistic {statistic!r}")

    grouped = readings.groupby(bins)
    values = grouped.agg(reduction).reindex(index)
    return xr.Dataset(
        data_vars={
            "value": ("time", values.to_numpy(dtype=float)),
            "count": ("time", grouped.size().reindex(index, fill_value=0).to_numpy()),
        },
        coords={"time": edges[:-1]},
        attrs={"variable": variable, "unit": unit, "source": source},
    )
