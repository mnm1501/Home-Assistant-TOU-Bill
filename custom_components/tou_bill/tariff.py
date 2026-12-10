"""Tariff and metering calculations independent of Home Assistant."""
from datetime import time, timedelta
from math import isfinite

from .const import DEFAULTS, WINDOWS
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


def clock_seconds(value):
    parsed = time.fromisoformat(value)
    return parsed.hour * 3600 + parsed.minute * 60 + parsed.second


def in_window(clock, window):
    start, end = window
    if start < end:
        return start <= clock < end
    return clock >= start or clock < end


def overlaps(first, second):
    return in_window(first[0], second) or in_window(second[0], first)


class Tariff:
    """The selected daily clock windows and prices."""

    def __init__(self, config):
        self.settings = {key: config.get(key, value) for key, value in DEFAULTS.items()
                         if not isinstance(value, bool)}
        self.windows = {
            key: (clock_seconds(self.settings[f"{key}_start"]),
                  clock_seconds(self.settings[f"{key}_end"]))
            for key in WINDOWS
        }
        self.boundaries = sorted({0, 86400, *range(3600, 86400, 3600),
                                  *(point for span in self.windows.values() for point in span)})


def add_interval(data, start, end, energy, zone, tariff=None):
    """Split UTC samples at local tariff boundaries and midnight."""
    tariff = tariff or Tariff(DEFAULTS)
    rates = tariff.settings
    windows = tariff.windows
    seconds = (end - start).total_seconds()
    while start < end:
        local = start.astimezone(zone)
        clock = local.hour * 3600 + local.minute * 60 + local.second + local.microsecond / 1e6
        boundary = next(point for point in tariff.boundaries if point > clock)
        stop = min(end, start + timedelta(seconds=boundary - clock))
        duration = (stop - start).total_seconds()
        day = local.date().isoformat()
        month = day[:7]
        changes = totals()
        if data.get("day") != day:
            previous_day = (local.date() - timedelta(days=1)).isoformat()
            if data.get("day") == previous_day:
                data.update(yesterday_day=previous_day, yesterday=data["daily"])
            data.update(day=day, daily=totals(), window=[0., 0., 0., 0.],
                        super_kwh=0., settled=False, supply_posted=False)
        if data.get("month") != month:
            data.update(month=month, monthly=totals())
        if not data.get("supply_posted", data["daily"]["supply"] != 0):
            changes["supply"] = rates["daily_supply"]
            data["supply_posted"] = True
        imports, exports, home = (
            None if value is None else value * duration / seconds for value in energy
        )
        import_band = next((key for key in ("peak", "offpeak")
                            if in_window(clock, windows[key])), "shoulder")
        import_rate = rates[f"{import_band}_rate"]
        feed_in_rate = rates["feed_in_rate" if in_window(clock, windows["feed_in"])
                             else "other_feed_in_rate"]
        changes.update(import_kwh=imports or 0, export_kwh=exports or 0,
                       home_kwh=home or 0, usage=(imports or 0) * import_rate,
                       home_usage=(home or 0) * import_rate,
                       feed_in=(exports or 0) * feed_in_rate)
        if imports is None or exports is None or home is None:
            changes["missing_hours"] = duration / 3600
        if in_window(clock, windows["super_export"]):
            topup = min(exports or 0, max(0, rates["super_export_cap"] - data["super_kwh"]))
            changes["super_export"] = topup * rates["super_export_rate"]
            data["super_kwh"] += topup
        if in_window(clock, windows["zerohero"]):
            window = data["window"]
            window[0] += imports or 0
            window[1] += home or 0
            window[2] += duration if imports is not None else 0
            window[3] += duration if home is not None else 0
            window_start, window_end = windows["zerohero"]
            window_end = window_end or 86400
            if boundary == window_end and stop - start == timedelta(seconds=boundary - clock):
                if not data["settled"]:
                    imports_window, home_window, grid_coverage, home_coverage = window
                    required = window_end - window_start
                    limit = rates["zerohero_limit"] * required / 3600
                    if grid_coverage >= required - .001 and round(imports_window, 10) < limit:
                        changes["zerohero"] = rates["zerohero_credit"]
                    if home_coverage >= required - .001 and round(home_window, 10) < limit:
                        changes["home_zerohero"] = rates["zerohero_credit"]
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
