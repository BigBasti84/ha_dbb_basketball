"""Sensors per team: standing, last game, next game, matchday, player statistics."""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from datetime import datetime
from typing import Any

from homeassistant.components.sensor import (
    SensorDeviceClass,
    SensorEntity,
    SensorEntityDescription,
    SensorStateClass,
)
from homeassistant.core import HomeAssistant
from homeassistant.helpers import entity_registry as er
from homeassistant.helpers.device_registry import DeviceEntryType, DeviceInfo
from homeassistant.helpers.entity_platform import AddEntitiesCallback
from homeassistant.helpers.update_coordinator import CoordinatorEntity
from homeassistant.util import slugify

from . import DbbConfigEntry
from .const import ATTRIBUTION, DOMAIN
from .coordinator import DbbCoordinator, DbbStatsCoordinator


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


def _stats_attrs(d: dict[str, Any]) -> dict[str, Any]:
    stats = d.get("statistik") or {}
    return {
        "spieler": stats.get("spieler") or [],
        "stand": stats.get("stand"),
        "quelle": stats.get("quelle"),
        "ausstehend": stats.get("ausstehend", 0),
        "ausstehend_spiele": stats.get("ausstehend_spiele") or [],
    }


_PLAYER_KEYS = (
    "name",
    "person_id",
    "player_id",
    "nummer",
    "punkte",
    "spiele",
    "dreier",
    "freiwuerfe",
    "fouls",
    "team_rang",
    "liga_rang",
    "liga_anzahl_spieler",
    "letztes_spiel_punkte",
    "letztes_spiel_datum",
    "letztes_spiel_status",
    "statistik_ausstehend",
    "dbb_punkte",
    "dbb_spiele",
    "dbb_schnitt",
    "dbb_stand",
)


def _player_info(d: dict[str, Any]) -> dict[str, Any]:
    return (d.get("statistik") or {}).get("spieler_info") or {}


def _player_attrs(d: dict[str, Any]) -> dict[str, Any]:
    info = _player_info(d)
    if "hinweis" in info:
        return {"person_id": info.get("person_id"), "hinweis": info["hinweis"]}
    return {key: info.get(key) for key in _PLAYER_KEYS}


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


# Only for leagues with player statistics (statisticType != 0).
STATS_SENSOR = DbbSensorDescription(
    key="spielerstatistik",
    translation_key="spielerstatistik",
    icon="mdi:account-group",
    value_fn=lambda d: (d.get("statistik") or {}).get("spiele_mit_statistik"),
    attrs_fn=_stats_attrs,
    unrecorded=frozenset({"spieler"}),
)

# Only when a player (person ID) is set in the options.
PLAYER_SENSOR = DbbSensorDescription(
    key="spieler_schnitt",
    translation_key="spieler_schnitt",
    icon="mdi:basketball-hoop",
    native_unit_of_measurement="Pkt./Spiel",
    state_class=SensorStateClass.MEASUREMENT,
    suggested_display_precision=1,
    value_fn=lambda d: _player_info(d).get("schnitt"),
    attrs_fn=_player_attrs,
)


async def async_setup_entry(
    hass: HomeAssistant, entry: DbbConfigEntry, async_add_entities: AddEntitiesCallback
) -> None:
    coordinator = entry.runtime_data
    descriptions = list(SENSORS)
    stats = coordinator.stats
    stats_descriptions = []
    if stats is not None:
        stats_descriptions.append(STATS_SENSOR)
        if coordinator.player_person_id is not None:
            stats_descriptions.append(PLAYER_SENSOR)
    descriptions += stats_descriptions
    # Remove statistics entities that no longer apply (player option cleared,
    # league without statistics), so they do not stay behind as unavailable.
    registry = er.async_get(hass)
    keys = {d.key for d in descriptions}
    for extra in (STATS_SENSOR, PLAYER_SENSOR):
        if extra.key in keys:
            continue
        entity_id = registry.async_get_entity_id("sensor", DOMAIN, f"{coordinator.team_id}_{extra.key}")
        if entity_id:
            registry.async_remove(entity_id)
    entities: list[DbbSensor] = [DbbSensor(coordinator, d) for d in SENSORS]
    if stats is not None:
        # Statistics sensors follow their own coordinator (own refresh schedule).
        entities += [DbbSensor(stats, d, coordinator) for d in stats_descriptions]
    async_add_entities(entities)


class DbbSensor(CoordinatorEntity[DbbCoordinator | DbbStatsCoordinator], SensorEntity):
    _attr_has_entity_name = True
    _attr_attribution = ATTRIBUTION
    entity_description: DbbSensorDescription

    def __init__(
        self,
        coordinator: DbbCoordinator | DbbStatsCoordinator,
        description: DbbSensorDescription,
        main: DbbCoordinator | None = None,
    ) -> None:
        super().__init__(coordinator)
        self.entity_description = description
        main = main or coordinator  # type: ignore[assignment]
        assert isinstance(main, DbbCoordinator)
        entry = main.config_entry
        self._attr_unique_id = f"{main.team_id}_{description.key}"
        # Stable, German entity IDs, independent of the HA language.
        self.entity_id = f"sensor.{slugify(entry.title)}_{description.key}"
        self._unrecorded_attributes = description.unrecorded
        self._attr_device_info = DeviceInfo(
            identifiers={(DOMAIN, str(main.team_id))},
            name=entry.title,
            manufacturer="Deutscher Basketball Bund",
            model=(main.data or {}).get("liga"),
            entry_type=DeviceEntryType.SERVICE,
            configuration_url=f"https://www.basketball-bund.net/index.jsp?Action=103&liga_id={(main.data or {}).get('liga_id')}",
        )

    @property
    def native_value(self) -> Any:
        return self.entity_description.value_fn(self.coordinator.data or {})

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        return self.entity_description.attrs_fn(self.coordinator.data or {})
