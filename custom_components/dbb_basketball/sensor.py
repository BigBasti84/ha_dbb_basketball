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
from homeassistant.core import HomeAssistant, callback
from homeassistant.helpers import entity_registry as er
from homeassistant.helpers.device_registry import DeviceEntryType, DeviceInfo
from homeassistant.helpers.entity_platform import AddEntitiesCallback
from homeassistant.helpers.update_coordinator import CoordinatorEntity
from homeassistant.util import slugify

from . import DbbConfigEntry
from .const import ATTRIBUTION, DOMAIN
from .coordinator import DbbCoordinator, DbbLiveCoordinator, DbbStatsCoordinator
from .nbn23_logic import LIVE_STATES, SOURCE_NBN23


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
    "quelle",
)


def _player_info(d: dict[str, Any]) -> dict[str, Any]:
    return (d.get("statistik") or {}).get("spieler_info") or {}


def _player_attrs(d: dict[str, Any]) -> dict[str, Any]:
    info = _player_info(d)
    if "hinweis" in info:
        return {"person_id": info.get("person_id"), "hinweis": info["hinweis"], "quelle": info.get("quelle")}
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


_LIVE_KEYS = (
    "gegner",
    "heimspiel",
    "spielstand",
    "heim",
    "gast",
    "punkte_heim",
    "punkte_gast",
    "viertel",
    "viertel_text",
    "restzeit",
    "abgeschlossene_viertel",
    "stand_nach_viertel",
    "periodenzahl",
    "zeit",
    "viertel_ergebnisse",
    "spieler_punkte",
    "spieler_fouls",
    "status_roh",
    "anpfiff",
    "sekunden_bis_anpfiff",
    "beendet_um",
    "ausblenden_um",
    "spiel_id",
    "fehler",
    "aktualisiert",
)


def _live_attrs(d: dict[str, Any]) -> dict[str, Any]:
    return {key: d.get(key) for key in _LIVE_KEYS}


# Live game from DBB.Scores (every team entry; "kein_spiel" without account).
LIVE_SENSOR = DbbSensorDescription(
    key="live_spiel",
    translation_key="live_spiel",
    icon="mdi:basketball",
    device_class=SensorDeviceClass.ENUM,
    options=LIVE_STATES,
    value_fn=lambda d: d.get("state") or LIVE_STATES[0],
    attrs_fn=_live_attrs,
    unrecorded=frozenset({"viertel_ergebnisse", "zeit", "restzeit", "viertel_text", "sekunden_bis_anpfiff"}),
)


def _has_nbn23_stats(stats: DbbStatsCoordinator | None) -> bool:
    data = (stats.data if stats is not None else None) or {}
    return ((data.get("statistik") or {}).get("quelle")) == SOURCE_NBN23


async def async_setup_entry(
    hass: HomeAssistant, entry: DbbConfigEntry, async_add_entities: AddEntitiesCallback
) -> None:
    coordinator: DbbCoordinator = entry.runtime_data
    stats = coordinator.stats
    has_dbb_stats = bool((coordinator.data or {}).get("hat_statistik"))
    # Statistics sensors: leagues with DBB statistics, or DBB.Scores data
    # (e.g. U10, whose league has no DBB statistics).
    stats_descriptions: list[DbbSensorDescription] = [STATS_SENSOR]
    if stats is not None and stats.has_player:
        stats_descriptions.append(PLAYER_SENSOR)
    wanted_now = stats is not None and (has_dbb_stats or _has_nbn23_stats(stats))
    # Wait for DBB.Scores data instead of removing the entities when a
    # DBB.Scores player is configured (the account entry may load later).
    deferred = stats is not None and not wanted_now and coordinator.nbn23_player_fid is not None

    registry = er.async_get(hass)
    keep = {d.key for d in stats_descriptions} if (wanted_now or deferred) else set()
    for extra in (STATS_SENSOR, PLAYER_SENSOR):
        if extra.key in keep:
            continue
        entity_id = registry.async_get_entity_id("sensor", DOMAIN, f"{coordinator.team_id}_{extra.key}")
        if entity_id:
            registry.async_remove(entity_id)

    entities: list[DbbSensor] = [DbbSensor(coordinator, d) for d in SENSORS]
    if coordinator.live is not None:
        entities.append(DbbSensor(coordinator.live, LIVE_SENSOR, coordinator))
    if wanted_now and stats is not None:
        # Statistics sensors follow their own coordinator (own refresh schedule).
        entities += [DbbSensor(stats, d, coordinator) for d in stats_descriptions]
    async_add_entities(entities)

    if deferred and stats is not None:

        listening: list[Callable[[], None]] = []

        @callback
        def _stop() -> None:
            while listening:
                listening.pop()()

        @callback
        def _add_when_available() -> None:
            if not listening or not _has_nbn23_stats(stats):
                return
            _stop()
            async_add_entities([DbbSensor(stats, d, coordinator) for d in stats_descriptions])

        listening.append(stats.async_add_listener(_add_when_available))
        entry.async_on_unload(_stop)


class DbbSensor(
    CoordinatorEntity[DbbCoordinator | DbbStatsCoordinator | DbbLiveCoordinator], SensorEntity
):
    _attr_has_entity_name = True
    _attr_attribution = ATTRIBUTION
    entity_description: DbbSensorDescription

    def __init__(
        self,
        coordinator: DbbCoordinator | DbbStatsCoordinator | DbbLiveCoordinator,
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
