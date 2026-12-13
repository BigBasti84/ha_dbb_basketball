"""Data update coordinator: one per team (config entry)."""

from __future__ import annotations

import logging
from typing import Any

from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant, callback
from homeassistant.helpers.aiohttp_client import async_get_clientsession
from homeassistant.helpers.update_coordinator import DataUpdateCoordinator, UpdateFailed
from homeassistant.util import dt as dt_util

from . import logic
from .api import DbbApi, DbbApiError
from .const import CONF_PLAYER_PERSON_ID, CONF_TEAM_ID, DOMAIN

_LOGGER = logging.getLogger(__name__)


class DbbCoordinator(DataUpdateCoordinator[dict[str, Any]]):
    """League data (results, table, matchdays) of one team."""

    config_entry: ConfigEntry

    def __init__(self, hass: HomeAssistant, entry: ConfigEntry) -> None:
        super().__init__(
            hass,
            _LOGGER,
            config_entry=entry,
            name=f"{DOMAIN} {entry.title}",
            update_interval=logic.INTERVAL_DEFAULT,
        )
        self.team_id: int = int(entry.data[CONF_TEAM_ID])
        self.api = DbbApi(async_get_clientsession(hass))
        person = entry.options.get(CONF_PLAYER_PERSON_ID)
        self.player_person_id: int | None = int(person) if person else None
        # Inputs of the statistics coordinator, set on every successful refresh.
        self.liga_id: int | None = None
        self.matches: list[logic.Match] = []
        # Player statistics (only for leagues with statistics), see DbbStatsCoordinator.
        self.stats: DbbStatsCoordinator | None = None

    async def _async_update_data(self) -> dict[str, Any]:
        try:
            # The league ID changes every season; resolve it on every refresh.
            team = await self.api.team_matches(self.team_id)
            league = logic.pick_league(team.get("matches"))
            if league is None:
                raise UpdateFailed(f"Team {self.team_id}: no league found (new season not set up yet?)")
            liga_id = int(league["ligaId"])
            schedule = await self.api.schedule(liga_id)
            table = await self.api.table(liga_id)
        except DbbApiError as err:
            raise UpdateFailed(str(err)) from err

        # The table endpoint has the more complete ligaData (actualMatchDay etc.).
        league = (table.get("ligaData") or schedule.get("ligaData") or league)
        now = dt_util.now()
        state = logic.build_state(
            self.team_id, league, schedule.get("matches"), table.get("tabelle"), now
        )
        if state["team"] is None:
            state["team"] = (team.get("team") or {}).get("teamName")
        interval = state.pop("interval")
        if interval != self.update_interval:
            _LOGGER.debug("%s: polling every %s", self.name, interval)
            self.update_interval = interval
        state["hat_statistik"] = logic.league_has_statistics(league)
        self.liga_id = liga_id
        self.matches = logic.normalize_matches(schedule.get("matches"))
        state["aktualisiert"] = now.isoformat()
        return state


class DbbStatsCoordinator(DataUpdateCoordinator[dict[str, Any]]):
    """Player statistics from the box scores, on their own schedule.

    Box scores arrive later than results (and an empty template may come
    first), so they are refreshed hourly/3-hourly while games are pending,
    otherwise daily and whenever the league coordinator sees a new or changed
    result of the team. Errors never fail this coordinator: the last
    statistics are kept.
    """

    config_entry: ConfigEntry

    def __init__(self, hass: HomeAssistant, entry: ConfigEntry, main: DbbCoordinator) -> None:
        super().__init__(
            hass,
            _LOGGER,
            config_entry=entry,
            name=f"{DOMAIN} {entry.title} statistics",
            update_interval=logic.STATS_INTERVAL_IDLE,
        )
        self.main = main
        self.team_id = main.team_id
        self.player_person_id = main.player_person_id
        # matchId -> (result string, confirmed, team player lines or None) when fetched
        self._boxscores: dict[int, tuple[str | None, bool, list[dict[str, Any]] | None]] = {}
        self._scorers: dict[str, Any] | None = None
        self._stats_warned = False
        self._signature: tuple[Any, ...] | None = None

    @callback
    def async_start(self) -> None:
        """Follow the league coordinator: refresh when the team's results change."""
        self._signature = logic.results_signature(self.main.matches, self.team_id)
        self.config_entry.async_on_unload(self.main.async_add_listener(self._main_updated))

    @callback
    def _main_updated(self) -> None:
        if not self.main.last_update_success:
            return
        signature = logic.results_signature(self.main.matches, self.team_id)
        if signature != self._signature:
            self._signature = signature
            _LOGGER.debug("%s: team results changed, refreshing statistics", self.name)
            self.config_entry.async_create_background_task(
                self.hass, self.async_request_refresh(), f"{self.name} refresh"
            )

    async def _async_update_data(self) -> dict[str, Any]:
        try:
            return await self._async_statistics()
        except Exception as err:  # noqa: BLE001 - statistics must never break the entry
            _LOGGER.warning("%s: statistics update failed, keeping the last values (%s)", self.name, err)
            return self.data or {"statistik": None}

    async def _async_statistics(self) -> dict[str, Any]:
        matches = self.main.matches
        liga_id = self.main.liga_id
        if liga_id is None or not matches:
            return self.data or {"statistik": None}
        games = logic.boxscore_games(matches, self.team_id)
        wanted = {m.match_id for m in games}
        for match_id in list(self._boxscores):
            if match_id not in wanted:
                del self._boxscores[match_id]
        errors: list[str] = []
        for m in games:
            if not logic.boxscore_needs_fetch(m, self._boxscores.get(m.match_id), self.team_id):
                continue
            try:
                data = await self.main.api.boxscore(m.match_id)
            except DbbApiError as err:
                errors.append(str(err))
                continue
            self._boxscores[m.match_id] = (m.result, m.confirmed, logic.team_player_lines(data, self.team_id))
        if errors:
            if not self._stats_warned:
                _LOGGER.warning(
                    "%s: %d box score(s) could not be loaded, keeping the last statistics (%s)",
                    self.name,
                    len(errors),
                    errors[0],
                )
                self._stats_warned = True
        else:
            self._stats_warned = False

        now = dt_util.now()
        entries = [(m, self._boxscores[m.match_id][2]) for m in games if m.match_id in self._boxscores]
        stats = logic.build_statistics(entries, self.team_id, self.player_person_id, now)
        interval = logic.stats_interval(logic.pending_games(entries, self.team_id, now), now)
        if interval != self.update_interval:
            _LOGGER.debug("%s: statistics every %s", self.name, interval)
            self.update_interval = interval

        if self.player_person_id is not None:
            try:
                body, charset = await self.main.api.scorers_page(liga_id)
                self._scorers = logic.parse_league_scorers(logic.decode_page(body, charset))
            except DbbApiError as err:
                _LOGGER.debug("%s: league scorers page not available: %s", self.name, err)
            team_name = (self.main.data or {}).get("team")
            stats["spieler_info"] = logic.player_summary(
                stats, self.player_person_id, self._scorers, team_name
            )
        return {"statistik": stats}
