"""DBB Basketball: results, matchdays and standings from basketball-bund.net."""

from __future__ import annotations

from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant

from .const import PLATFORMS
from .coordinator import DbbCoordinator, DbbStatsCoordinator

type DbbConfigEntry = ConfigEntry[DbbCoordinator]


async def async_setup_entry(hass: HomeAssistant, entry: DbbConfigEntry) -> bool:
    coordinator = DbbCoordinator(hass, entry)
    await coordinator.async_config_entry_first_refresh()
    if (coordinator.data or {}).get("hat_statistik"):
        stats = DbbStatsCoordinator(hass, entry, coordinator)
        await stats.async_refresh()  # never fails; errors keep empty statistics
        stats.async_start()
        coordinator.stats = stats
    entry.runtime_data = coordinator
    await hass.config_entries.async_forward_entry_setups(entry, PLATFORMS)
    return True


async def async_unload_entry(hass: HomeAssistant, entry: DbbConfigEntry) -> bool:
    return await hass.config_entries.async_unload_platforms(entry, PLATFORMS)
