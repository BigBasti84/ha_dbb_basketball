"""Binary sensor per team: a game of the team is running (DBB.Scores live data)."""

from __future__ import annotations

from typing import Any

from homeassistant.components.binary_sensor import BinarySensorEntity
from homeassistant.core import HomeAssistant
from homeassistant.helpers.device_registry import DeviceEntryType, DeviceInfo
from homeassistant.helpers.entity_platform import AddEntitiesCallback
from homeassistant.helpers.update_coordinator import CoordinatorEntity
from homeassistant.util import slugify

from . import DbbConfigEntry
from .const import DOMAIN
from .coordinator import DbbCoordinator, DbbLiveCoordinator
from .nbn23_logic import STATE_RUNNING


async def async_setup_entry(
    hass: HomeAssistant, entry: DbbConfigEntry, async_add_entities: AddEntitiesCallback
) -> None:
    coordinator: DbbCoordinator = entry.runtime_data
    if coordinator.live is not None:
        async_add_entities([DbbGameRunning(coordinator.live, coordinator)])


class DbbGameRunning(CoordinatorEntity[DbbLiveCoordinator], BinarySensorEntity):
    _attr_has_entity_name = True
    _attr_translation_key = "spiel_laeuft"
    _attr_icon = "mdi:basketball"
    _attr_attribution = "Daten: DBB.Scores (NBN23)"

    def __init__(self, coordinator: DbbLiveCoordinator, main: DbbCoordinator) -> None:
        super().__init__(coordinator)
        entry = main.config_entry
        self._attr_unique_id = f"{main.team_id}_spiel_laeuft"
        self.entity_id = f"binary_sensor.{slugify(entry.title)}_spiel_laeuft"
        self._attr_device_info = DeviceInfo(
            identifiers={(DOMAIN, str(main.team_id))},
            name=entry.title,
            manufacturer="Deutscher Basketball Bund",
            model=(main.data or {}).get("liga"),
            entry_type=DeviceEntryType.SERVICE,
        )

    @property
    def is_on(self) -> bool:
        return (self.coordinator.data or {}).get("state") == STATE_RUNNING

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        d = self.coordinator.data or {}
        return {"spielstand": d.get("spielstand"), "viertel": d.get("viertel"), "fehler": d.get("fehler")}
