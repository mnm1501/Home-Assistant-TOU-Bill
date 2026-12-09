"""Home Assistant UI for the meter and tariff settings."""
import voluptuous as vol

from homeassistant import config_entries
from homeassistant.core import callback
from homeassistant.helpers import selector

from .const import DEFAULTS, DOMAIN, ROLES, WINDOWS
from .tariff import clock_seconds, overlaps


def _schema(values):
    fields = {}
    for role in ROLES:
        entity = selector.EntitySelector(selector.EntitySelectorConfig(domain="sensor"))
        fields[vol.Required(role, default=values[role]) if role in values
               else vol.Required(role)] = entity

    for key, default in DEFAULTS.items():
        if isinstance(default, bool):
            widget = selector.BooleanSelector()
        elif isinstance(default, str):
            widget = selector.TimeSelector()
        else:
            widget = selector.NumberSelector(selector.NumberSelectorConfig(
                min=0, step="any", mode=selector.NumberSelectorMode.BOX
            ))
        fields[vol.Required(key, default=values.get(key, default))] = widget
    return vol.Schema(fields)


def _errors(values):
    times = {
        key: (clock_seconds(values[f"{key}_start"]), clock_seconds(values[f"{key}_end"]))
        for key in WINDOWS
    }
    if any(start == end for start, end in times.values()):
        return {"base": "empty_window"}
    if overlaps(times["peak"], times["offpeak"]):
        return {"base": "overlapping_import_windows"}
    if any(times[key][0] > times[key][1] and times[key][1] != 0
           for key in ("super_export", "zerohero")):
        return {"base": "credit_window_crosses_midnight"}
    if (values["grid_import"] == values["grid_export"]
            and values["reverse_import"] == values["reverse_export"]):
        return {"base": "same_grid_direction"}
    return {}


class TouBillConfigFlow(config_entries.ConfigFlow, domain=DOMAIN):
    """Create one bill ledger."""

    VERSION = 1

    async def async_step_user(self, user_input=None):
        if self._async_current_entries():
            return self.async_abort(reason="already_configured")
        if user_input is not None and not (errors := _errors(user_input)):
            return self.async_create_entry(title="TOU Electricity Bill", data=user_input)
        return self.async_show_form(
            step_id="user", data_schema=_schema(user_input or {}),
            errors=errors if user_input is not None else {},
        )

    async def async_step_import(self, user_input):
        """Convert the legacy YAML sensor block to an editable entry."""
        if self._async_current_entries():
            return self.async_abort(reason="already_configured")
        return self.async_create_entry(title="TOU Electricity Bill", data=user_input)

    @staticmethod
    @callback
    def async_get_options_flow(config_entry):
        return TouBillOptionsFlow()


class TouBillOptionsFlow(config_entries.OptionsFlow):
    """Edit existing meter and tariff settings."""

    async def async_step_init(self, user_input=None):
        if user_input is not None and not (errors := _errors(user_input)):
            return self.async_create_entry(title="", data=user_input)
        values = user_input or {**self.config_entry.data, **self.config_entry.options}
        return self.async_show_form(
            step_id="init", data_schema=_schema(values),
            errors=errors if user_input is not None else {},
        )
