"""Composable solar report views using the original science renderers.

Data is supplied by the notebook. These outputs never open a data source or own
the application's clock, navigation or selection state.
"""

from .linked import component


def space_weather_forecast(kp, forecast):
    """Seven daily Kp cards, with probabilities joined only by their valid date.

    ``kp`` is the model returned by ``constellation_insights.science.solar.kp_model``;
    ``forecast`` holds the independently issued flare/proton probability days.
    """
    return component("ci-space-weather-forecast", {"kp": kp, "forecast": forecast})


def planetary_kp(kp):
    """Compare measured Kp, three-day forecasts and the daily longer outlook."""
    return component("ci-planetary-kp", {"kp": kp})


def solar_activity(events, wind=None):
    """Class, daily activity, solar wind/Bz and cumulative flare plots.

    Events retain their selected UTC interval and catalog coverage. Wind values
    are independent UTC bins; missing values remain gaps in their own trace.
    """
    return component("ci-solar-activity", {"events": events, "wind": wind})
