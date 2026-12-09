"""YAML-configured billing sensors backed by a persistent meter ledger."""
from datetime import datetime, timedelta

import voluptuous as vol

from homeassistant.components.sensor import (
    PLATFORM_SCHEMA as SENSOR_PLATFORM_SCHEMA,
    SensorDeviceClass,
    SensorEntity,
)
from homeassistant.const import ATTR_UNIT_OF_MEASUREMENT
from homeassistant.helpers import config_validation as cv
from homeassistant.helpers.event import async_track_time_interval
from homeassistant.helpers.storage import Store
from homeassistant.util import dt as dt_util

from .tariff import ROLES, add_interval, interval_kwh, metrics, reading, totals

DOMAIN = "tou_bill"
PLATFORM_SCHEMA = SENSOR_PLATFORM_SCHEMA.extend({
    **{vol.Required(role): cv.entity_id for role in ROLES},
    vol.Optional("grid_import_sign", default=1): vol.In((-1, 1)),
    vol.Optional("grid_export_sign", default=1): vol.In((-1, 1)),
})


async def async_setup_platform(hass, config, async_add_entities, discovery_info=None):
    """Start one ledger for the configured grid and household meters."""
    if DOMAIN in hass.data:
        return
    store = Store(hass, 1, DOMAIN)
    data = await store.async_load() or {}
    zone = dt_util.get_time_zone(hass.config.time_zone)
    sources = [config[role] for role in ROLES]
    signs = [config.get(f"{role}_sign", 1) for role in ROLES]
    signature = [sources, signs]

    sensors = [
        BillSensor(data, period, key, label)
        for period in ("daily", "monthly")
        for key, label in (
            ("grid_bill", "Grid bill"),
            ("without_solar_battery", "Bill without solar or battery"),
            ("savings", "Solar and battery savings"),
        )
    ]

    async def sample(now):
        now = dt_util.as_utc(now)
        samples = []
        for entity_id, sign in zip(sources, signs):
            state = hass.states.get(entity_id)
            samples.append(
                reading(state.state, state.attributes.get(ATTR_UNIT_OF_MEASUREMENT), sign)
                if state is not None else None
            )

        last_time = data.get("last_time")
        if last_time:
            start = datetime.fromisoformat(last_time)
            seconds = (now - start).total_seconds()
            if seconds <= 0:
                return
            energy = [None] * len(ROLES)
            if seconds <= 900 and data.get("sources") == signature:
                energy = [
                    interval_kwh(previous, current, seconds)
                    for previous, current in zip(data["last_samples"], samples)
                ]
            add_interval(data, start, now, energy, zone)

        data.update(last_time=now.isoformat(), last_samples=samples, sources=signature)
        store.async_delay_save(lambda: data, 5)
        for sensor in sensors:
            if sensor.hass is not None and sensor.entity_id is not None:
                sensor.async_write_ha_state()

    await sample(dt_util.utcnow())
    async_add_entities(sensors)
    hass.data[DOMAIN] = async_track_time_interval(hass, sample, timedelta(seconds=15))


class BillSensor(SensorEntity):
    """A running cost estimate for a local calendar period."""

    _attr_should_poll = False
    _attr_device_class = SensorDeviceClass.MONETARY
    _attr_native_unit_of_measurement = "AUD"

    def __init__(self, ledger, period, key, label):
        self._ledger = ledger
        self._period = period
        self._key = key
        self._attr_unique_id = f"tou_bill_{period}_{key}"
        self._attr_name = f"TOU {label} {'today' if period == 'daily' else 'this month'}"

    @property
    def native_value(self):
        values = self._ledger.get(self._period)
        return round(metrics(values)[self._key], 2) if values else None

    @property
    def extra_state_attributes(self):
        values = self._ledger.get(self._period, totals())
        return {
            "period": self._ledger.get("day" if self._period == "daily" else "month"),
            **{key: round(value, 5) for key, value in values.items()},
        }
