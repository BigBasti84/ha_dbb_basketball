"""DBB Basketball: results, matchdays and standings from basketball-bund.net.

Two kinds of config entries share the domain: one per team, and at most one
"DBB.Scores-Konto" (account for the DBB.Scores app backend, NBN23) that the
team entries use for scoresheet statistics and the live game.
"""

from __future__ import annotations

import logging
from typing import Any

from homeassistant.config_entries import ConfigEntry, ConfigEntryState
from homeassistant.const import EVENT_HOMEASSISTANT_CLOSE
from homeassistant.core import Event, HomeAssistant, ServiceCall, callback
from homeassistant.exceptions import ConfigEntryAuthFailed, ConfigEntryNotReady, ServiceValidationError
from homeassistant.helpers import config_validation as cv
from homeassistant.helpers.event import async_call_later
from homeassistant.helpers.typing import ConfigType
from homeassistant.util.ssl import get_default_context

from .const import (
    CONF_API_KEY,
    CONF_DEVICE_ID,
    CONF_EMAIL,
    CONF_ENTRY_TYPE,
    CONF_REFRESH_TOKEN,
    DATA_ACCOUNT,
    DOMAIN,
    ENTRY_TYPE_ACCOUNT,
    PLATFORMS,
)
from .coordinator import DbbCoordinator, DbbLiveCoordinator, DbbStatsCoordinator
from .nbn23 import Nbn23Account, Nbn23AuthError, Nbn23Error, create_session

_LOGGER = logging.getLogger(__name__)

type DbbConfigEntry = ConfigEntry[Any]

CONFIG_SCHEMA = cv.config_entry_only_config_schema(DOMAIN)

SERVICE_NBN23_DIAGNOSE = "nbn23_diagnose"
DIAGNOSE_DELAY = 30  # s after the account entry is set up (temporary, v0.4.5)


def is_account_entry(entry: ConfigEntry) -> bool:
    return entry.data.get(CONF_ENTRY_TYPE) == ENTRY_TYPE_ACCOUNT


async def async_setup(hass: HomeAssistant, config: ConfigType) -> bool:
    async def diagnose(call: ServiceCall) -> None:
        account = hass.data.get(DATA_ACCOUNT)
        if account is None:
            raise ServiceValidationError("No DBB.Scores account entry is set up")
        await _async_diagnose(hass, account)

    hass.services.async_register(DOMAIN, SERVICE_NBN23_DIAGNOSE, diagnose)
    return True


async def _async_diagnose(hass: HomeAssistant, account: Nbn23Account) -> None:
    """Run the temporary NBN23 diagnostics with the U12 team (else the first team with DBB.Scores ids)."""
    teams: list[tuple[bool, str, str]] = []
    for entry in hass.config_entries.async_entries(DOMAIN):
        if is_account_entry(entry) or entry.state is not ConfigEntryState.LOADED:
            continue
        coordinator: DbbCoordinator = entry.runtime_data
        if coordinator.liga_id is None or not coordinator.season_team_id:
            continue
        teams.append(("U12" not in entry.title, str(coordinator.liga_id), str(coordinator.season_team_id)))
    teams.sort(key=lambda team: team[0])
    comp, team_fid = (teams[0][1], teams[0][2]) if teams else (None, None)
    try:
        await account.async_diagnose(comp, team_fid)
    except Nbn23Error as err:
        _LOGGER.warning("DBB.Scores diagnose not run: %s", err)


async def async_setup_entry(hass: HomeAssistant, entry: DbbConfigEntry) -> bool:
    if is_account_entry(entry):
        return await _async_setup_account(hass, entry)
    coordinator = DbbCoordinator(hass, entry)
    await coordinator.async_config_entry_first_refresh()
    # Statistics: DBB.Scores when an account exists, else DBB box scores
    # (only leagues with statistics). Never fails; errors keep the last values.
    stats = DbbStatsCoordinator(hass, entry, coordinator)
    await stats.async_refresh()
    stats.async_start()
    coordinator.stats = stats
    live = DbbLiveCoordinator(hass, entry, coordinator)
    await live.async_refresh()
    coordinator.live = live
    entry.runtime_data = coordinator
    await hass.config_entries.async_forward_entry_setups(entry, PLATFORMS)
    return True


async def async_unload_entry(hass: HomeAssistant, entry: DbbConfigEntry) -> bool:
    if is_account_entry(entry):
        if hass.data.get(DATA_ACCOUNT) is entry.runtime_data:
            hass.data.pop(DATA_ACCOUNT, None)
        await entry.runtime_data.async_close()
        _refresh_teams(hass)
        return True
    coordinator: DbbCoordinator = entry.runtime_data
    if coordinator.live is not None:
        coordinator.live.async_shutdown_timers()
    return await hass.config_entries.async_unload_platforms(entry, PLATFORMS)


async def _async_setup_account(hass: HomeAssistant, entry: DbbConfigEntry) -> bool:
    def save_refresh_token(token: str) -> None:
        hass.config_entries.async_update_entry(entry, data={**entry.data, CONF_REFRESH_TOKEN: token})

    device_id = entry.data[CONF_DEVICE_ID]
    if device_id != device_id.upper():
        # the app sends an UPPERCASE UUID as x-device-id; keep the stored id in that form
        device_id = device_id.upper()
        hass.config_entries.async_update_entry(entry, data={**entry.data, CONF_DEVICE_ID: device_id})

    # own session: Home Assistant's shared one sends its own User-Agent, which
    # the NBN23 backend answers with an HTML 502 (see nbn23.create_session)
    account = Nbn23Account(
        create_session(get_default_context()),
        entry.data[CONF_API_KEY],
        entry.data[CONF_REFRESH_TOKEN],
        device_id,
        save_refresh_token,
        entry.data.get(CONF_EMAIL, ""),
    )
    try:
        await account.async_validate()
    except Nbn23AuthError as err:
        await account.async_close()
        raise ConfigEntryAuthFailed(str(err)) from err
    except Nbn23Error as err:
        await account.async_close()
        raise ConfigEntryNotReady(str(err)) from err
    except Exception:
        await account.async_close()
        raise

    async def close_on_stop(_event: Event) -> None:
        await account.async_close()

    entry.async_on_unload(hass.bus.async_listen_once(EVENT_HOMEASSISTANT_CLOSE, close_on_stop))
    account.entry_id = entry.entry_id
    entry.runtime_data = account
    hass.data[DATA_ACCOUNT] = account

    async def register_then_refresh() -> None:
        # Register this device once (as the app does on a new device), then let
        # the team entries fetch statistics and the live game.
        await account.async_register_device()
        _refresh_teams(hass)

    entry.async_create_background_task(hass, register_then_refresh(), f"{DOMAIN} device registration")

    @callback
    def diagnose_later(_now: Any) -> None:
        entry.async_create_background_task(hass, _async_diagnose(hass, account), f"{DOMAIN} nbn23 diagnose")

    entry.async_on_unload(async_call_later(hass, DIAGNOSE_DELAY, diagnose_later))
    return True


def _refresh_teams(hass: HomeAssistant) -> None:
    """Statistics and live game of all team entries follow the account at once."""
    for entry in hass.config_entries.async_entries(DOMAIN):
        if is_account_entry(entry) or entry.state is not ConfigEntryState.LOADED:
            continue
        coordinator: DbbCoordinator = entry.runtime_data
        for target in (coordinator.stats, coordinator.live):
            if target is not None:
                entry.async_create_background_task(
                    hass, target.async_request_refresh(), f"{DOMAIN} account changed"
                )
