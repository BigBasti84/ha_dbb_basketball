"""DBB Basketball: results, matchdays and standings from basketball-bund.net.

Two kinds of config entries share the domain: one per team, and at most one
"DBB.Scores-Konto" (account for the DBB.Scores app backend, NBN23) that the
team entries use for scoresheet statistics and the live game.
"""

from __future__ import annotations

from typing import Any

from homeassistant.config_entries import ConfigEntry, ConfigEntryState
from homeassistant.const import EVENT_HOMEASSISTANT_CLOSE
from homeassistant.core import Event, HomeAssistant
from homeassistant.exceptions import ConfigEntryAuthFailed, ConfigEntryNotReady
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
from .nbn23 import Nbn23Account, Nbn23AuthError, Nbn23Error, build_graphql_ssl_contexts, create_session

type DbbConfigEntry = ConfigEntry[Any]


def is_account_entry(entry: ConfigEntry) -> bool:
    return entry.data.get(CONF_ENTRY_TYPE) == ENTRY_TYPE_ACCOUNT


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
    # the NBN23 backend answers with an HTML 502 (see nbn23.create_session).
    # GraphQL calls get their own SSL contexts (the gateway rejects the TLS
    # ClientHello of Python's default context on OpenSSL 3); Firebase calls keep
    # Home Assistant's context, which is never changed.
    graphql_ssl = await hass.async_add_executor_job(build_graphql_ssl_contexts)
    account = Nbn23Account(
        create_session(get_default_context()),
        entry.data[CONF_API_KEY],
        entry.data[CONF_REFRESH_TOKEN],
        device_id,
        save_refresh_token,
        entry.data.get(CONF_EMAIL, ""),
        graphql_ssl,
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
