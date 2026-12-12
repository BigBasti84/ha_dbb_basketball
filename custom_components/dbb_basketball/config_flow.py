"""Config flow: one entry per team, identified by DBB's permanent team ID."""

from __future__ import annotations

from typing import Any

import voluptuous as vol

from homeassistant.config_entries import ConfigFlow, ConfigFlowResult
from homeassistant.const import CONF_NAME
from homeassistant.helpers.aiohttp_client import async_get_clientsession

from . import logic
from .api import DbbApi, DbbApiError
from .const import CONF_TEAM_ID, DOMAIN


class DbbConfigFlow(ConfigFlow, domain=DOMAIN):
    VERSION = 1

    async def async_step_user(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        errors: dict[str, str] = {}
        if user_input is not None:
            team_id = int(user_input[CONF_TEAM_ID])
            await self.async_set_unique_id(str(team_id))
            self._abort_if_unique_id_configured()
            try:
                data = await DbbApi(async_get_clientsession(self.hass)).team_matches(team_id)
            except DbbApiError:
                errors["base"] = "cannot_connect"
            else:
                team = data.get("team") or {}
                league = logic.pick_league(data.get("matches"))
                if not team or league is None:
                    errors[CONF_TEAM_ID] = "team_not_found"
                else:
                    default = " ".join(
                        p for p in (team.get("teamName"), team.get("teamAkj")) if p
                    )
                    title = (user_input.get(CONF_NAME) or "").strip() or default
                    return self.async_create_entry(title=title, data={CONF_TEAM_ID: team_id})

        schema = vol.Schema(
            {
                vol.Required(CONF_TEAM_ID): vol.All(vol.Coerce(int), vol.Range(min=1)),
                vol.Optional(CONF_NAME): str,
            }
        )
        return self.async_show_form(step_id="user", data_schema=schema, errors=errors)
