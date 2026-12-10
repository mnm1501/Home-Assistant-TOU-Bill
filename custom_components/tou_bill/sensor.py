"""Billing sensors backed by a persistent meter ledger."""
from datetime import datetime, timedelta

import voluptuous as vol
from homeassistant import config_entries
from homeassistant.components import recorder
from homeassistant.core import SupportsResponse, callback
from homeassistant.exceptions import HomeAssistantError

from homeassistant.components.sensor import (
    PLATFORM_SCHEMA as SENSOR_PLATFORM_SCHEMA,
    SensorDeviceClass,
    SensorEntity,
)
from homeassistant.const import ATTR_UNIT_OF_MEASUREMENT, UnitOfEnergy
from homeassistant.helpers import config_validation as cv
from homeassistant.helpers.event import async_track_time_interval
from homeassistant.helpers.storage import Store
from homeassistant.util import dt as dt_util

from .const import DEFAULTS, DOMAIN, ROLES
from .history import load_month
from .tariff import Tariff, add_interval, interval_kwh, metrics, reading

PLATFORM_SCHEMA = SENSOR_PLATFORM_SCHEMA.extend({
    **{vol.Required(role): cv.entity_id for role in ROLES},
    vol.Optional("grid_import_sign", default=1): vol.In((-1, 1)),
    vol.Optional("grid_export_sign", default=1): vol.In((-1, 1)),
})


async def async_setup_platform(hass, config, async_add_entities, discovery_info=None):
    """Import existing YAML once; user options take precedence after import."""
    if hass.config_entries.async_entries(DOMAIN):
        return
    settings = {
        **DEFAULTS,
        **{role: config[role] for role in ROLES},
        "reverse_import": config["grid_import_sign"] == -1,
        "reverse_export": config["grid_export_sign"] == -1,
    }
    hass.async_create_task(hass.config_entries.flow.async_init(
        DOMAIN, context={"source": config_entries.SOURCE_IMPORT}, data=settings
    ))


async def async_setup_entry(hass, entry, async_add_entities):
    """Start one ledger for the configured grid and household meters."""
    config = {**entry.data, **entry.options}
    store = Store(hass, 1, DOMAIN)
    data = await store.async_load() or {}
    zone = dt_util.get_time_zone(hass.config.time_zone)
    sources = [config[role] for role in ROLES]
    signs = [-1 if config.get("reverse_import") else 1,
             -1 if config.get("reverse_export") else 1, 1]
    signature = [sources, signs]
    tariff = Tariff(config)
    previous_tariff = data.get("tariff", Tariff(DEFAULTS).settings)
    if data and (previous_tariff != tariff.settings or data.get("sources") != signature):
        data["window"] = [0., 0., 0., 0.]
    data["tariff"] = tariff.settings

    sensors = [
        BillSensor(data, period, key, label)
        for period in ("daily", "monthly", "yesterday")
        for key, label in (
            ("grid_bill", "Grid bill"),
            ("without_solar_battery", "Bill without solar or battery"),
            ("savings", "Solar and battery savings"),
            ("import_kwh", "Grid import energy"),
            ("export_kwh", "Grid export energy"),
            ("home_kwh", "Household energy"),
        )
    ]

    pending_intervals = None

    @callback
    def publish():
        for sensor in sensors:
            if sensor.hass is not None and sensor.entity_id is not None:
                sensor.async_write_ha_state()

    async def sample(now):
        nonlocal previous_tariff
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
            if (seconds <= 900 and data.get("sources") == signature
                    and previous_tariff == tariff.settings):
                energy = [
                    interval_kwh(previous, current, seconds)
                    for previous, current in zip(data["last_samples"], samples)
                ]
            add_interval(data, start, now, energy, zone, tariff)
            if pending_intervals is not None:
                pending_intervals.append((start, now, energy))

        data.update(last_time=now.isoformat(), last_samples=samples, sources=signature)
        previous_tariff = tariff.settings
        store.async_delay_save(lambda: data, 5)
        publish()

    async def import_month(call):
        nonlocal pending_intervals
        if pending_intervals is not None:
            raise HomeAssistantError("A TOU month import is already running.")
        if "recorder" not in hass.config.components:
            raise HomeAssistantError("The Recorder integration must be running to import TOU history.")
        cutoff = datetime.fromisoformat(data["last_time"])
        local_cutoff = cutoff.astimezone(zone)
        month_start = local_cutoff.replace(day=1, hour=0, minute=0, second=0, microsecond=0)
        month_start = dt_util.as_utc(month_start)
        elapsed = (cutoff - month_start).total_seconds()
        if elapsed <= 0:
            raise HomeAssistantError("This month has no elapsed meter history yet.")

        pending_intervals = []
        try:
            rebuilt, coverage = await recorder.get_instance(hass).async_add_executor_job(
                load_month, hass, month_start, cutoff, sources, signs,
                data["last_samples"], zone, tariff,
            )
            if hass.data.get(DOMAIN) is not runtime:
                raise HomeAssistantError("TOU settings changed during the import. Try again.")
            if dt_util.now().astimezone(zone).strftime("%Y-%m") != rebuilt["month"]:
                raise HomeAssistantError("The calendar month changed during the import. Try again.")
            missing_hours = rebuilt["monthly"]["missing_hours"]
            coverage_pct = {
                role: round(seconds / elapsed * 100, 2)
                for role, seconds in zip(ROLES, coverage)
            }
            if not all(coverage):
                raise HomeAssistantError(
                    f"No usable Recorder history for at least one selected meter: {coverage_pct}."
                )
            if missing_hours > .001 and not call.data["allow_incomplete"]:
                raise HomeAssistantError(
                    f"Recorder has {missing_hours:.2f} hours with incomplete meter data. "
                    f"Coverage (%): {coverage_pct}. Enable Allow incomplete history to proceed."
                )

            # Keep metering that happened while the database query was running.
            for start, stop, energy in pending_intervals:
                add_interval(rebuilt, start, stop, energy, zone, tariff)
            data.update(rebuilt)
            await store.async_save(data)
            publish()
            return {
                "month": rebuilt["month"],
                "recorder_through": cutoff.astimezone(zone).isoformat(),
                "recorder_coverage_percent": coverage_pct,
                "recorder_missing_hours": round(missing_hours, 4),
            }
        finally:
            pending_intervals = None

    await sample(dt_util.utcnow())
    async_add_entities(sensors)
    cancel = async_track_time_interval(hass, sample, timedelta(seconds=15))
    runtime = (cancel, store, data)
    hass.data[DOMAIN] = runtime
    hass.services.async_register(
        DOMAIN, "import_month", import_month,
        schema=vol.Schema({vol.Optional("allow_incomplete", default=False): cv.boolean}),
        supports_response=SupportsResponse.OPTIONAL,
    )


class BillSensor(SensorEntity):
    """Cost or energy for a local calendar period."""

    _attr_should_poll = False

    def __init__(self, ledger, period, key, label):
        self._ledger = ledger
        self._period = period
        self._key = key
        self._is_energy = key.endswith("_kwh")
        self._attr_device_class = (
            SensorDeviceClass.ENERGY if self._is_energy else SensorDeviceClass.MONETARY
        )
        self._attr_native_unit_of_measurement = (
            UnitOfEnergy.KILO_WATT_HOUR if self._is_energy else "AUD"
        )
        self._attr_unique_id = f"tou_bill_{period}_{key}"
        suffix = {"daily": "today", "monthly": "this month", "yesterday": "yesterday"}
        self._attr_name = f"TOU {label} {suffix[period]}"

    @property
    def native_value(self):
        values = self._ledger.get(self._period)
        if values is None:
            return None
        if self._is_energy:
            return round(values[self._key], 3)
        return round(metrics(values)[self._key], 2)

    @property
    def extra_state_attributes(self):
        values = self._ledger.get(self._period)
        if values is None:
            return {}
        date_key = {"daily": "day", "monthly": "month", "yesterday": "yesterday_day"}
        return {
            "period": self._ledger.get(date_key[self._period]),
            **{key: round(value, 5) for key, value in values.items()},
        }
