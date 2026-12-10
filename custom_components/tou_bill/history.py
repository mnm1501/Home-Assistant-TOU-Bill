"""Reconstruct billing intervals from Recorder state history."""
from datetime import timedelta

from .tariff import add_interval, interval_kwh, reading

LOOKAROUND = timedelta(minutes=15)


def meter_segments(points, start, end):
    """Yield contiguous intervals with an estimated kW or a missing reading."""
    cursor = start
    if points and points[-1][0] < end:
        points = [*points, (end, None)]
    for (left, previous), (right, current) in zip(points, points[1:]):
        clip_start, clip_end = max(left, start), min(right, end)
        if clip_start >= clip_end:
            continue
        if cursor < clip_start:
            yield cursor, clip_start, None
        seconds = (right - left).total_seconds()
        power = None
        if previous is not None and previous[0] == "power":
            # Recorder reports state changes. A constant state is held until
            # the next change, including a change to unknown or unavailable.
            power = max(0, previous[1])
        elif right - left <= LOOKAROUND:
            delta = interval_kwh(previous, current, seconds)
            power = None if delta is None else delta * 3600 / seconds
        yield clip_start, clip_end, power
        cursor = clip_end
    if cursor < end:
        yield cursor, end, None


def replay_period(ledger, meter_points, start, end, zone, tariff):
    """Merge independent meter timelines and price their shared intervals."""
    streams = [iter(meter_segments(points, start, end)) for points in meter_points]
    segments = [next(stream) for stream in streams]
    covered = [0.] * len(streams)
    cursor = start
    while cursor < end:
        stop = min(segment[1] for segment in segments)
        seconds = (stop - cursor).total_seconds()
        energy = [
            None if segment[2] is None else segment[2] * seconds / 3600
            for segment in segments
        ]
        for index, value in enumerate(energy):
            if value is not None:
                covered[index] += seconds
        add_interval(ledger, cursor, stop, energy, zone, tariff)
        cursor = stop
        if cursor < end:
            for index, segment in enumerate(segments):
                if segment[1] == cursor:
                    segments[index] = next(streams[index])
    return covered


def load_month(hass, start, end, sources, signs, samples, zone, tariff):
    """Read at most one day at a time and return a separate ledger."""
    from homeassistant.components.recorder.history import get_significant_states

    ledger = {}
    coverage = [0.] * len(sources)
    cursor = start
    while cursor < end:
        stop = min(end, cursor + timedelta(days=1))
        # Fetch samples on either side of each chunk to preserve cumulative
        # deltas and tariff allocation across the chunk boundary.
        history = get_significant_states(
            hass, cursor - LOOKAROUND, min(end, stop + LOOKAROUND),
            entity_ids=list(dict.fromkeys(sources)),
            significant_changes_only=False,
        )
        meter_points = []
        for entity_id, sign, sample in zip(sources, signs, samples):
            points = {
                state.last_updated: reading(
                    state.state, state.attributes.get("unit_of_measurement"), sign
                )
                for state in history.get(entity_id, [])
            }
            if stop == end:
                points[end] = sample
            meter_points.append(sorted(points.items()))
        chunk_coverage = replay_period(ledger, meter_points, cursor, stop, zone, tariff)
        for index, seconds in enumerate(chunk_coverage):
            coverage[index] += seconds
        cursor = stop
    return ledger, coverage
