"""Sensors per team: standing, last game, next game, matchday."""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from datetime import datetime
from typing import Any

from homeassistant.components.sensor import (
    SensorDeviceClass,
    SensorEntity,
    SensorEntityDescription,
)
from homeassistant.core import HomeAssistant
from homeassistant.helpers.device_registry import DeviceEntryType, DeviceInfo
from homeassistant.helpers.entity_platform import AddEntitiesCallback
from homeassistant.helpers.update_coordinator import CoordinatorEntity
from homeassistant.util import slugify

from . import DbbConfigEntry
from .const import ATTRIBUTION, DOMAIN
from .coordinator import DbbCoordinator


def _standing_attrs(d: dict[str, Any]) -> dict[str, Any]:
    row = d.get("eigene_zeile") or {}
    return {
        "team": d.get("team"),
        "liga": d.get("liga"),
        "liga_id": d.get("liga_id"),
        "saison": d.get("saison"),
        "altersklasse": d.get("altersklasse"),
        "tabelle_offiziell": d.get("tabelle_offiziell"),
        "anzahl_teams": len(d.get("tabelle") or []),
        "spiele": row.get("spiele"),
        "siege": row.get("siege"),
        "niederlagen": row.get("niederlagen"),
        "unentschieden": row.get("unentschieden"),
        "punkte": row.get("punkte"),
        "koerbe": row.get("koerbe"),
        "gegenkoerbe": row.get("gegenkoerbe"),
        "differenz": row.get("differenz"),
        "tabelle": d.get("tabelle"),
        "aktualisiert": d.get("aktualisiert"),
    }


def _game_attrs(key: str) -> Callable[[dict[str, Any]], dict[str, Any]]:
    def attrs(d: dict[str, Any]) -> dict[str, Any]:
        return dict(d.get(key) or {})

    return attrs


def _next_kickoff(d: dict[str, Any]) -> datetime | None:
    game = d.get("naechstes_spiel") or {}
    value = game.get("anpfiff")
    return datetime.fromisoformat(value) if value else None


@dataclass(frozen=True, kw_only=True)
class DbbSensorDescription(SensorEntityDescription):
    value_fn: Callable[[dict[str, Any]], Any]
    attrs_fn: Callable[[dict[str, Any]], dict[str, Any]]
    unrecorded: frozenset[str] = frozenset()


SENSORS: tuple[DbbSensorDescription, ...] = (
    DbbSensorDescription(
        key="tabellenplatz",
        translation_key="tabellenplatz",
        icon="mdi:podium",
        value_fn=lambda d: (d.get("eigene_zeile") or {}).get("platz"),
        attrs_fn=_standing_attrs,
        unrecorded=frozenset({"tabelle"}),
    ),
    DbbSensorDescription(
        key="letztes_spiel",
        translation_key="letztes_spiel",
        icon="mdi:basketball",
        value_fn=lambda d: (d.get("letztes_spiel") or {}).get("ergebnis"),
        attrs_fn=_game_attrs("letztes_spiel"),
    ),
    DbbSensorDescription(
        key="naechstes_spiel",
        translation_key="naechstes_spiel",
        icon="mdi:calendar-clock",
        device_class=SensorDeviceClass.TIMESTAMP,
        value_fn=_next_kickoff,
        attrs_fn=_game_attrs("naechstes_spiel"),
    ),
    DbbSensorDescription(
        key="spieltag",
        translation_key="spieltag",
        icon="mdi:calendar-month",
        value_fn=lambda d: (d.get("spieltag") or {}).get("spieltag"),
        attrs_fn=_game_attrs("spieltag"),
        unrecorded=frozenset(
            {"spiele", "vorherige_spiele", "naechste_spiele", "spielfrei", "naechste_spielfrei"}
        ),
    ),
)


async def async_setup_entry(
    hass: HomeAssistant, entry: DbbConfigEntry, async_add_entities: AddEntitiesCallback
) -> None:
    coordinator = entry.runtime_data
    async_add_entities(DbbSensor(coordinator, description) for description in SENSORS)


class DbbSensor(CoordinatorEntity[DbbCoordinator], SensorEntity):
    _attr_has_entity_name = True
    _attr_attribution = ATTRIBUTION
    entity_description: DbbSensorDescription

    def __init__(self, coordinator: DbbCoordinator, description: DbbSensorDescription) -> None:
        super().__init__(coordinator)
        self.entity_description = description
        entry = coordinator.config_entry
        self._attr_unique_id = f"{coordinator.team_id}_{description.key}"
        # Stable, German entity IDs, independent of the HA language.
        self.entity_id = f"sensor.{slugify(entry.title)}_{description.key}"
        self._unrecorded_attributes = description.unrecorded
        self._attr_device_info = DeviceInfo(
            identifiers={(DOMAIN, str(coordinator.team_id))},
            name=entry.title,
            manufacturer="Deutscher Basketball Bund",
            model=(coordinator.data or {}).get("liga"),
            entry_type=DeviceEntryType.SERVICE,
            configuration_url=f"https://www.basketball-bund.net/index.jsp?Action=103&liga_id={(coordinator.data or {}).get('liga_id')}",
        )

    @property
    def native_value(self) -> Any:
        return self.entity_description.value_fn(self.coordinator.data or {})

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        return self.entity_description.attrs_fn(self.coordinator.data or {})
