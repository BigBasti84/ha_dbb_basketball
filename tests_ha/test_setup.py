"""Set the integration up in a real Home Assistant core with recorded API answers.

Needs `pytest-homeassistant-custom-component` (not part of CI):
    pip install pytest-homeassistant-custom-component
    python -m pytest tests_ha -q
"""

import datetime as dt
import json
import pathlib
import zoneinfo

import pytest
from freezegun import freeze_time

from homeassistant import config_entries
from homeassistant.core import HomeAssistant
from homeassistant.data_entry_flow import FlowResultType
from homeassistant.helpers import entity_registry as er
from pytest_homeassistant_custom_component.common import MockConfigEntry

from custom_components.dbb_basketball.const import BASE_URL, CONF_TEAM_ID, DOMAIN

FIX = pathlib.Path(__file__).resolve().parents[1] / "tests" / "fixtures"
NOW = dt.datetime(2026, 12, 12, 22, 40, tzinfo=zoneinfo.ZoneInfo("Europe/Berlin"))


@pytest.fixture(autouse=True)
def auto_enable_custom_integrations(enable_custom_integrations):
    yield


@pytest.fixture
def dbb_api(aioclient_mock):
    for team, liga in ((313156, 53840), (165476, 53867)):
        for path, name in (
            (f"team/id/{team}/matches", f"team_{team}"),
            (f"competition/spielplan/id/{liga}", f"spielplan_{liga}"),
            (f"competition/table/id/{liga}", f"table_{liga}"),
        ):
            aioclient_mock.get(f"{BASE_URL}/{path}", text=(FIX / f"{name}.json").read_text(encoding="utf-8"))
    aioclient_mock.get(f"{BASE_URL}/team/id/999/matches", json={"status": "0", "data": {"team": None, "matches": []}})
    return aioclient_mock


async def _setup(hass: HomeAssistant, team: int, title: str) -> MockConfigEntry:
    await hass.config.async_set_time_zone("Europe/Berlin")
    entry = MockConfigEntry(domain=DOMAIN, title=title, unique_id=str(team), data={CONF_TEAM_ID: team})
    entry.add_to_hass(hass)
    with freeze_time(NOW):
        assert await hass.config_entries.async_setup(entry.entry_id)
        await hass.async_block_till_done()
    assert entry.state is config_entries.ConfigEntryState.LOADED
    return entry


async def test_u12_sensors(hass: HomeAssistant, dbb_api):
    await _setup(hass, 313156, "Slama Jama Gröbenzell U12")
    prefix = "sensor.slama_jama_grobenzell_u12"

    standing = hass.states.get(f"{prefix}_tabellenplatz")
    assert standing.state == "5"
    assert standing.attributes["tabelle_offiziell"] is True
    assert standing.attributes["punkte"] == 6
    assert len(standing.attributes["tabelle"]) == 8

    last = hass.states.get(f"{prefix}_letztes_spiel")
    assert last.state == "86:14"
    assert last.attributes["gegner"] == "SV Germering 2"
    assert last.attributes["ausgang"] == "sieg"

    nxt = hass.states.get(f"{prefix}_naechstes_spiel")
    assert nxt.state == "2026-12-13T08:00:00+00:00"
    assert nxt.attributes["gegner"] == "TuS Fürstenfeldbruck 3"

    md = hass.states.get(f"{prefix}_spieltag")
    assert md.state == "9"
    assert len(md.attributes["spiele"]) == 3
    assert md.attributes["vorheriger_spieltag"] == 8

    reg = er.async_get(hass)
    assert reg.async_get(f"{prefix}_tabellenplatz").unique_id == "313156_tabellenplatz"


async def test_u10_computed_table(hass: HomeAssistant, dbb_api):
    entry = await _setup(hass, 165476, "Slama Jama Gröbenzell U10")
    standing = hass.states.get("sensor.slama_jama_grobenzell_u10_tabellenplatz")
    assert standing.state == "4"
    assert standing.attributes["tabelle_offiziell"] is False
    assert standing.attributes["punkte"] == 5
    assert hass.states.get("sensor.slama_jama_grobenzell_u10_naechstes_spiel").attributes["datum"] == "2027-01-31"
    # Saturday: polls every 2 h
    assert entry.runtime_data.update_interval == dt.timedelta(hours=2)
    assert await hass.config_entries.async_unload(entry.entry_id)


async def test_config_flow(hass: HomeAssistant, dbb_api):
    result = await hass.config_entries.flow.async_init(DOMAIN, context={"source": config_entries.SOURCE_USER})
    assert result["type"] is FlowResultType.FORM

    bad = await hass.config_entries.flow.async_configure(result["flow_id"], {CONF_TEAM_ID: 999})
    assert bad["errors"] == {CONF_TEAM_ID: "team_not_found"}

    with freeze_time(NOW):
        done = await hass.config_entries.flow.async_configure(result["flow_id"], {CONF_TEAM_ID: 313156})
        await hass.async_block_till_done()
    assert done["type"] is FlowResultType.CREATE_ENTRY
    assert done["title"] == "Slama Jama Gröbenzell U12"
    assert done["data"] == {CONF_TEAM_ID: 313156}
