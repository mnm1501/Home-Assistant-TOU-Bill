"""Tariff and metering calculations independent of Home Assistant."""
from datetime import timedelta
from math import isfinite

ROLES = ("grid_import", "grid_export", "home")
FIELDS = ("import_kwh", "export_kwh", "home_kwh", "usage", "feed_in",
          "super_export", "zerohero", "home_usage", "home_zerohero",
          "supply", "missing_hours")


def totals():
    return dict.fromkeys(FIELDS, 0.0)


def reading(value, unit, sign=1):
    """Normalize a meter sample to kW or kWh."""
    units = {"W": ("power", .001), "kW": ("power", 1),
             "Wh": ("energy", .001), "kWh": ("energy", 1)}
    try:
        kind, scale = units[unit]
        number = float(value) * scale * sign
    except (TypeError, ValueError, KeyError):
        return None
    return (kind, number) if isfinite(number) else None


def interval_kwh(previous, current, seconds):
    if previous is None or current is None or previous[0] != current[0]:
        return None
    if previous[0] == "energy":
        delta = current[1] - previous[1]
        return delta if previous[1] >= 0 and delta >= 0 else None
    if seconds > 120:
        return None
    return max(0, previous[1]) * seconds / 3600


def add_interval(data, start, end, energy, zone):
    """Split a UTC interval at local clock-hour boundaries."""
    seconds = (end - start).total_seconds()
    while start < end:
        local = start.astimezone(zone)
        elapsed = local.minute * 60 + local.second + local.microsecond / 1e6
        stop = min(end, start + timedelta(seconds=3600 - elapsed))
        duration = (stop - start).total_seconds()
        day = local.date().isoformat()
        month = day[:7]
        if data.get("day") != day:
            data.update(day=day, daily=totals(), window=[0., 0., 0., 0.],
                        super_kwh=0., settled=False)
        if data.get("month") != month:
            data.update(month=month, monthly=totals())
        changes = totals()
        if data["daily"]["supply"] == 0:
            changes["supply"] = 1.705
        imports, exports, home = (
            None if value is None else value * duration / seconds for value in energy
        )
        hour = local.hour
        rate = .528 if 16 <= hour < 23 else 0 if 11 <= hour < 14 else .418
        changes.update(import_kwh=imports or 0, export_kwh=exports or 0,
                       home_kwh=home or 0, usage=(imports or 0) * rate,
                       home_usage=(home or 0) * rate)
        if imports is None or exports is None or home is None:
            changes["missing_hours"] = duration / 3600
        if 16 <= hour < 23:
            changes["feed_in"] = (exports or 0) * .02
        if 18 <= hour < 21:
            window = data["window"]
            window[0] += imports or 0
            window[1] += home or 0
            window[2] += duration if imports is not None else 0
            window[3] += duration if home is not None else 0
            topup = min(exports or 0, max(0, 15 - data["super_kwh"]))
            changes["super_export"] = topup * .08
            data["super_kwh"] += topup
        at_nine = stop.astimezone(zone).hour == 21 and hour == 20
        if at_nine and not data["settled"]:
            imports_window, home_window, grid_coverage, home_coverage = data["window"]
            changes["zerohero"] = float(grid_coverage >= 10799.999 and imports_window < .09)
            changes["home_zerohero"] = float(home_coverage >= 10799.999 and home_window < .09)
            data["settled"] = True
        for key, value in changes.items():
            data["daily"][key] += value
            data["monthly"][key] += value
        start = stop


def metrics(values):
    actual = values["supply"] + values["usage"] - sum(
        values[k] for k in ("feed_in", "super_export", "zerohero")
    )
    baseline = values["supply"] + values["home_usage"] - values["home_zerohero"]
    return {"grid_bill": actual, "without_solar_battery": baseline,
            "savings": baseline - actual}
