"""Config flow: one entry per team (DBB permanent team ID) and one DBB.Scores account."""

from __future__ import annotations

import uuid
from collections.abc import Mapping
from typing import Any

import voluptuous as vol

from homeassistant.config_entries import (
    ConfigEntry,
    ConfigFlow,
    ConfigFlowResult,
    OptionsFlowWithReload,
)
from homeassistant.const import CONF_NAME
from homeassistant.core import callback
from homeassistant.helpers.aiohttp_client import async_get_clientsession

from . import logic
from .api import DbbApi, DbbApiError
from .const import (
    ACCOUNT_TITLE,
    ACCOUNT_UNIQUE_ID,
    CONF_API_KEY,
    CONF_DEVICE_ID,
    CONF_EMAIL,
    CONF_ENTRY_TYPE,
    CONF_NBN23_PLAYER_FID,
    CONF_PASSWORD,
    CONF_PLAYER_PERSON_ID,
    CONF_REFRESH_TOKEN,
    CONF_TEAM_ID,
    DOMAIN,
    ENTRY_TYPE_ACCOUNT,
)
from .nbn23 import Nbn23AuthError, Nbn23Error, async_send_password_reset, async_sign_in

CONF_SEND_RESET = "send_reset"


class DbbConfigFlow(ConfigFlow, domain=DOMAIN):
    VERSION = 1

    def __init__(self) -> None:
        self._api_key: str | None = None
        self._email: str | None = None
        self._reset_sent = False

    @staticmethod
    @callback
    def async_get_options_flow(config_entry: ConfigEntry) -> DbbOptionsFlow:
        return DbbOptionsFlow()

    @classmethod
    @callback
    def async_supports_options_flow(cls, config_entry: ConfigEntry) -> bool:
        """Options (player IDs) only for team entries, not for the account."""
        return config_entry.data.get(CONF_ENTRY_TYPE) != ENTRY_TYPE_ACCOUNT

    async def async_step_user(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        """Menu: "Mannschaft hinzufügen" | "DBB.Scores-Konto"."""
        return self.async_show_menu(step_id="user", menu_options=["team", "account"])

    async def async_step_team(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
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
        return self.async_show_form(step_id="team", data_schema=schema, errors=errors)

    # ------------------------------------------------------------------ DBB.Scores account

    async def async_step_account(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        await self.async_set_unique_id(ACCOUNT_UNIQUE_ID)
        self._abort_if_unique_id_configured()
        return self.async_show_menu(step_id="account", menu_options=["account_login", "account_reset"])

    async def async_step_account_reset(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        """Send a password-reset mail (the app created the account with a generated password)."""
        errors: dict[str, str] = {}
        if user_input is not None:
            self._api_key = user_input[CONF_API_KEY].strip()
            self._email = user_input[CONF_EMAIL].strip()
            try:
                await async_send_password_reset(async_get_clientsession(self.hass), self._api_key, self._email)
            except Nbn23AuthError:
                errors["base"] = "reset_failed"
            except Nbn23Error:
                errors["base"] = "cannot_connect_nbn23"
            else:
                self._reset_sent = True
                return await self.async_step_account_login()
        schema = vol.Schema(
            {
                vol.Required(CONF_API_KEY, description={"suggested_value": self._api_key}): str,
                vol.Required(CONF_EMAIL, description={"suggested_value": self._email}): str,
            }
        )
        return self.async_show_form(step_id="account_reset", data_schema=schema, errors=errors)

    async def async_step_account_login(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        errors: dict[str, str] = {}
        if user_input is not None:
            self._api_key = user_input[CONF_API_KEY].strip()
            self._email = user_input[CONF_EMAIL].strip()
            try:
                refresh_token, _uid = await async_sign_in(
                    async_get_clientsession(self.hass), self._api_key, self._email, user_input[CONF_PASSWORD]
                )
            except Nbn23AuthError:
                errors["base"] = "invalid_auth"
            except Nbn23Error:
                errors["base"] = "cannot_connect_nbn23"
            else:
                await self.async_set_unique_id(ACCOUNT_UNIQUE_ID)
                self._abort_if_unique_id_configured()
                # Only the refresh token is stored, never the password.
                return self.async_create_entry(
                    title=ACCOUNT_TITLE,
                    data={
                        CONF_ENTRY_TYPE: ENTRY_TYPE_ACCOUNT,
                        CONF_API_KEY: self._api_key,
                        CONF_EMAIL: self._email,
                        CONF_REFRESH_TOKEN: refresh_token,
                        CONF_DEVICE_ID: str(uuid.uuid4()).upper(),
                    },
                )
        schema = vol.Schema(
            {
                vol.Required(CONF_API_KEY, description={"suggested_value": self._api_key}): str,
                vol.Required(CONF_EMAIL, description={"suggested_value": self._email}): str,
                vol.Required(CONF_PASSWORD): str,
            }
        )
        return self.async_show_form(
            step_id="account_login",
            data_schema=schema,
            errors=errors,
            description_placeholders={"reset_note": self._reset_note()},
        )

    def _reset_note(self) -> str:
        if not self._reset_sent:
            return ""
        return (
            f"Eine E-Mail zum Festlegen des Passworts wurde an {self._email} gesendet. "
            "Passwort über den Link setzen und hier eingeben. / A password reset mail was sent."
        )

    async def async_step_reauth(self, entry_data: Mapping[str, Any]) -> ConfigFlowResult:
        self._api_key = entry_data.get(CONF_API_KEY)
        self._email = entry_data.get(CONF_EMAIL)
        return await self.async_step_reauth_confirm()

    async def async_step_reauth_confirm(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        errors: dict[str, str] = {}
        entry = self._get_reauth_entry()
        if user_input is not None:
            session = async_get_clientsession(self.hass)
            api_key = entry.data[CONF_API_KEY]
            email = entry.data[CONF_EMAIL]
            if user_input.get(CONF_SEND_RESET):
                try:
                    await async_send_password_reset(session, api_key, email)
                except Nbn23AuthError:
                    errors["base"] = "reset_failed"
                except Nbn23Error:
                    errors["base"] = "cannot_connect_nbn23"
                else:
                    self._reset_sent = True
            elif not user_input.get(CONF_PASSWORD):
                errors["base"] = "invalid_auth"
            else:
                try:
                    refresh_token, _uid = await async_sign_in(session, api_key, email, user_input[CONF_PASSWORD])
                except Nbn23AuthError:
                    errors["base"] = "invalid_auth"
                except Nbn23Error:
                    errors["base"] = "cannot_connect_nbn23"
                else:
                    return self.async_update_reload_and_abort(
                        entry, data_updates={CONF_REFRESH_TOKEN: refresh_token}
                    )
        schema = vol.Schema(
            {
                vol.Optional(CONF_PASSWORD): str,
                vol.Optional(CONF_SEND_RESET, default=False): bool,
            }
        )
        return self.async_show_form(
            step_id="reauth_confirm",
            data_schema=schema,
            errors=errors,
            description_placeholders={"email": entry.data.get(CONF_EMAIL, ""), "reset_note": self._reset_note()},
        )


class DbbOptionsFlow(OptionsFlowWithReload):
    """Optional player for ``spieler_schnitt``: DBB person ID (box scores,
    fallback) and DBB.Scores player ID (scoresheet statistics, live points).

    Saving reloads the entry, so the sensor appears or disappears right away.
    """

    async def async_step_init(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        if user_input is not None:
            options: dict[str, Any] = {}
            if user_input.get(CONF_PLAYER_PERSON_ID):
                options[CONF_PLAYER_PERSON_ID] = int(user_input[CONF_PLAYER_PERSON_ID])
            fid = str(user_input.get(CONF_NBN23_PLAYER_FID) or "").strip()
            if fid:
                options[CONF_NBN23_PLAYER_FID] = fid
            return self.async_create_entry(data=options)

        current = self.config_entry.options.get(CONF_PLAYER_PERSON_ID)
        current_fid = self.config_entry.options.get(CONF_NBN23_PLAYER_FID)
        schema = vol.Schema(
            {
                vol.Optional(
                    CONF_PLAYER_PERSON_ID, description={"suggested_value": current}
                ): vol.All(vol.Coerce(int), vol.Range(min=1)),
                vol.Optional(CONF_NBN23_PLAYER_FID, description={"suggested_value": current_fid}): str,
            }
        )
        return self.async_show_form(step_id="init", data_schema=schema)
