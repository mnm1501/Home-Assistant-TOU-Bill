"""Set up the TOU Electricity Bill config entry."""
from .const import DOMAIN

PLATFORMS = ["sensor"]


async def async_setup_entry(hass, entry):
    """Load the billing sensors and reload them when options change."""
    await hass.config_entries.async_forward_entry_setups(entry, PLATFORMS)
    entry.async_on_unload(entry.add_update_listener(_async_reload))
    return True


async def _async_reload(hass, entry):
    await hass.config_entries.async_reload(entry.entry_id)


async def async_unload_entry(hass, entry):
    """Remove the sensors and stop sampling before a reload."""
    if not await hass.config_entries.async_unload_platforms(entry, PLATFORMS):
        return False
    if ledger := hass.data.pop(DOMAIN, None):
        cancel, store, data = ledger
        cancel()
        hass.services.async_remove(DOMAIN, "import_month")
        await store.async_save(data)
    return True
