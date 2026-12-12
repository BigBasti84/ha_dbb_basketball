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
from .const import CONF_TEAM_ID, DOMAIN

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
        state["aktualisiert"] = now.isoformat()
        return state
