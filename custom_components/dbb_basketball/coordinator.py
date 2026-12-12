"""Data update coordinator: one per team (config entry)."""

from __future__ import annotations

import logging
from typing import Any

from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant
from homeassistant.helpers.aiohttp_client import async_get_clientsession
from homeassistant.helpers.update_coordinator import DataUpdateCoordinator, UpdateFailed
from homeassistant.util import dt as dt_util

from . import logic
from .api import DbbApi, DbbApiError
from .const import CONF_PLAYER_PERSON_ID, CONF_TEAM_ID, DOMAIN

_LOGGER = logging.getLogger(__name__)


class DbbCoordinator(DataUpdateCoordinator[dict[str, Any]]):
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
        # matchId -> (result confirmed when fetched, team player lines)
        self._boxscores: dict[int, tuple[bool, list[dict[str, Any]]]] = {}
        self._stats_warned = False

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
        if state["hat_statistik"]:
            matches = logic.normalize_matches(schedule.get("matches"))
            state["statistik"] = await self._async_statistics(liga_id, matches, state["team"])
        state["aktualisiert"] = now.isoformat()
        return state

    async def _async_statistics(
        self, liga_id: int, matches: list[logic.Match], team_name: str | None
    ) -> dict[str, Any]:
        """Player statistics from the box scores; never fails the main refresh."""
        games = logic.boxscore_games(matches, self.team_id)
        wanted = {m.match_id for m in games}
        for match_id in list(self._boxscores):
            if match_id not in wanted:
                del self._boxscores[match_id]
        errors: list[str] = []
        for m in games:
            cached = self._boxscores.get(m.match_id)
            if cached is not None and cached[0]:
                continue  # result confirmed when fetched: box score is final
            try:
                data = await self.api.boxscore(m.match_id)
            except DbbApiError as err:
                errors.append(str(err))
                continue
            lines = logic.team_player_lines(data, self.team_id)
            if lines is None:
                continue  # statistics not entered yet; try again next refresh
            self._boxscores[m.match_id] = (m.confirmed, lines)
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

        counted = [(m, self._boxscores[m.match_id][1]) for m in games if m.match_id in self._boxscores]
        stats = logic.aggregate_player_stats(counted, self.team_id, self.player_person_id)
        if self.player_person_id is not None:
            scorers = None
            if any(r.get("ist_spieler") for r in stats["spieler"]):
                try:
                    body, charset = await self.api.scorers_page(liga_id)
                    scorers = logic.parse_league_scorers(logic.decode_page(body, charset))
                except DbbApiError as err:
                    _LOGGER.debug("%s: league scorers page not available: %s", self.name, err)
            stats["spieler_info"] = logic.player_summary(
                stats, self.player_person_id, scorers, team_name
            )
        return stats
