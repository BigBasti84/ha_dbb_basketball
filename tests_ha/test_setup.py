"""Set the integration up in a real Home Assistant core with recorded API answers.

Needs `pytest-homeassistant-custom-component` (not part of CI):
    pip install pytest-homeassistant-custom-component
    python -m pytest tests_ha -q
"""

import datetime as dt
import json
import pathlib
import zoneinfo
from unittest.mock import patch

import pytest
from freezegun import freeze_time

from homeassistant import config_entries
from homeassistant.core import HomeAssistant
from homeassistant.data_entry_flow import FlowResultType
from homeassistant.helpers import entity_registry as er
from pytest_homeassistant_custom_component.common import MockConfigEntry
from pytest_homeassistant_custom_component.test_util.aiohttp import AiohttpClientMockResponse

from custom_components.dbb_basketball.const import (
    BASE_URL,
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
    SCORERS_URL,
)
from custom_components.dbb_basketball.nbn23 import GRAPHQL_URL, LOOKUP_URL, REFRESH_URL, SEND_OOB_URL, SIGN_IN_URL

FIX = pathlib.Path(__file__).resolve().parents[1] / "tests" / "fixtures"
NOW = dt.datetime(2026, 12, 12, 22, 40, tzinfo=zoneinfo.ZoneInfo("Europe/Berlin"))


@pytest.fixture(autouse=True)
def auto_enable_custom_integrations(enable_custom_integrations):
    yield


@pytest.fixture(autouse=True)
def nbn23_session_mocked(hass, aioclient_mock):
    """The account's own session (v0.4.4) goes through the aiohttp mock as well."""
    with patch(
        "custom_components.dbb_basketball.create_session",
        side_effect=lambda *_a, **_k: aioclient_mock.create_session(hass.loop),
    ):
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
    for box in FIX.glob("boxscore_*.json"):
        if box.stem.count("_") != 1:
            continue  # dated recordings (e.g. *_2026-12-13) are for the unit tests
        match_id = box.stem.split("_")[1]
        aioclient_mock.get(f"{BASE_URL}/match/id/{match_id}/boxscore", text=box.read_text(encoding="utf-8"))
    aioclient_mock.get(
        SCORERS_URL.format(liga_id=53840),
        text=(FIX / "statistik_53840.html").read_text(encoding="utf-8"),
    )
    return aioclient_mock


async def _setup(hass: HomeAssistant, team: int, title: str, options: dict | None = None) -> MockConfigEntry:
    await hass.config.async_set_time_zone("Europe/Berlin")
    entry = MockConfigEntry(
        domain=DOMAIN, title=title, unique_id=str(team), data={CONF_TEAM_ID: team}, options=options or {}
    )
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
    assert result["type"] is FlowResultType.MENU
    assert result["menu_options"] == ["team", "account"]
    result = await hass.config_entries.flow.async_configure(result["flow_id"], {"next_step_id": "team"})
    assert result["type"] is FlowResultType.FORM and result["step_id"] == "team"

    bad = await hass.config_entries.flow.async_configure(result["flow_id"], {CONF_TEAM_ID: 999})
    assert bad["errors"] == {CONF_TEAM_ID: "team_not_found"}

    with freeze_time(NOW):
        done = await hass.config_entries.flow.async_configure(result["flow_id"], {CONF_TEAM_ID: 313156})
        await hass.async_block_till_done()
    assert done["type"] is FlowResultType.CREATE_ENTRY
    assert done["title"] == "Slama Jama Gröbenzell U12"
    assert done["data"] == {CONF_TEAM_ID: 313156}


async def test_u12_player_statistics(hass: HomeAssistant, dbb_api):
    await _setup(hass, 313156, "Slama Jama U12", {CONF_PLAYER_PERSON_ID: 1090674})

    stats = hass.states.get("sensor.slama_jama_u12_spielerstatistik")
    assert stats.state == "6"
    assert stats.attributes["stand"] == "2026-12-06"
    rows = stats.attributes["spieler"]
    assert len(rows) == 11
    assert rows[-1]["name"] == "Anonyme Spieler" and rows[-1]["punkte"] == 39
    assert [r["name"] for r in rows if r["ist_spieler"]] == ["Paul Leinmüller"]

    paul = hass.states.get("sensor.slama_jama_u12_spieler_schnitt")
    assert float(paul.state) == 10.0
    assert paul.attributes["unit_of_measurement"] == "Pkt./Spiel"
    assert paul.attributes["punkte"] == 40
    assert paul.attributes["spiele"] == 4
    assert paul.attributes["dreier"] == 5
    assert paul.attributes["freiwuerfe"] == "1/2"
    assert paul.attributes["fouls"] == 1
    assert paul.attributes["team_rang"] == 3
    assert paul.attributes["liga_rang"] == 13
    assert paul.attributes["player_id"] == 4529452
    assert paul.attributes["letztes_spiel_status"] == "erfasst"
    assert paul.attributes["statistik_ausstehend"] == []
    assert (paul.attributes["dbb_punkte"], paul.attributes["dbb_spiele"], paul.attributes["dbb_stand"]) == (
        40,
        4,
        "2026-12-12",
    )
    assert stats.attributes["ausstehend"] == 0
    assert stats.attributes["ausstehend_spiele"] == []

    # the four existing sensors are unchanged
    assert hass.states.get("sensor.slama_jama_u12_tabellenplatz").state == "5"


async def test_u12_without_player_has_no_player_sensor(hass: HomeAssistant, dbb_api):
    await _setup(hass, 313156, "Slama Jama U12")
    assert hass.states.get("sensor.slama_jama_u12_spielerstatistik").state == "6"
    assert hass.states.get("sensor.slama_jama_u12_spieler_schnitt") is None


async def test_player_not_found(hass: HomeAssistant, dbb_api):
    await _setup(hass, 313156, "Slama Jama U12", {CONF_PLAYER_PERSON_ID: 1})
    state = hass.states.get("sensor.slama_jama_u12_spieler_schnitt")
    assert state.state == "unknown"
    assert state.attributes["hinweis"] == "Spieler nicht gefunden"


async def test_u10_has_no_statistics(hass: HomeAssistant, dbb_api):
    await _setup(hass, 165476, "Slama Jama U10", {CONF_PLAYER_PERSON_ID: 1090674})
    assert hass.states.get("sensor.slama_jama_u10_spielerstatistik") is None
    assert hass.states.get("sensor.slama_jama_u10_spieler_schnitt") is None
    assert hass.states.get("sensor.slama_jama_u10_tabellenplatz").state == "4"


async def test_boxscore_errors_keep_main_sensors(hass: HomeAssistant, aioclient_mock):
    for path, name in (
        ("team/id/313156/matches", "team_313156"),
        ("competition/spielplan/id/53840", "spielplan_53840"),
        ("competition/table/id/53840", "table_53840"),
    ):
        aioclient_mock.get(f"{BASE_URL}/{path}", text=(FIX / f"{name}.json").read_text(encoding="utf-8"))
    for box in FIX.glob("boxscore_*.json"):
        if box.stem.count("_") != 1:
            continue
        aioclient_mock.get(f"{BASE_URL}/match/id/{box.stem.split('_')[1]}/boxscore", status=500)
    aioclient_mock.get(SCORERS_URL.format(liga_id=53840), status=500)
    await _setup(hass, 313156, "Slama Jama U12", {CONF_PLAYER_PERSON_ID: 1090674})
    assert hass.states.get("sensor.slama_jama_u12_tabellenplatz").state == "5"
    assert hass.states.get("sensor.slama_jama_u12_spielerstatistik").state == "0"
    assert hass.states.get("sensor.slama_jama_u12_spieler_schnitt").state == "unknown"


async def test_options_flow_sets_and_clears_player(hass: HomeAssistant, dbb_api):
    entry = await _setup(hass, 313156, "Slama Jama U12")
    assert hass.states.get("sensor.slama_jama_u12_spieler_schnitt") is None

    result = await hass.config_entries.options.async_init(entry.entry_id)
    assert result["type"] is FlowResultType.FORM
    with freeze_time(NOW):
        result = await hass.config_entries.options.async_configure(
            result["flow_id"], {CONF_PLAYER_PERSON_ID: 1090674}
        )
        await hass.async_block_till_done()
    assert result["type"] is FlowResultType.CREATE_ENTRY
    assert entry.options == {CONF_PLAYER_PERSON_ID: 1090674}
    assert float(hass.states.get("sensor.slama_jama_u12_spieler_schnitt").state) == 10.0

    result = await hass.config_entries.options.async_init(entry.entry_id)
    with freeze_time(NOW):
        result = await hass.config_entries.options.async_configure(result["flow_id"], {})
        await hass.async_block_till_done()
    assert entry.options == {}
    assert hass.states.get("sensor.slama_jama_u12_spieler_schnitt") is None
    assert er.async_get(hass).async_get_entity_id("sensor", DOMAIN, "313156_spieler_schnitt") is None


# --------------------------------------------------------------------------- DBB.Scores (NBN23)

NBN23_FIXTURES = {
    ("teamSchedule", "446829"): "nbn23_schedule_53840_446829_2026-12-13",
    ("teamSchedule", "459975"): "nbn23_schedule_53867_459975_2026-12-13",
    ("getTeam", "446829"): "nbn23_team_53840_446829_2026-12-13",
    ("getTeam", "459975"): "nbn23_team_53867_459975_2026-12-13",
    ("GetPlayerInfo", "4529452"): "nbn23_playerinfo_53840_4529452_2026-12-13",
    ("GetPlayerInfo", "4334541"): "nbn23_playerinfo_53867_4334541_2026-12-13",
}


def _graphql(method, url, data):
    body = json.loads(data) if isinstance(data, (str, bytes)) else data
    op = body["operationName"]
    v = body["variables"]
    if op == "CreateUser":
        return AiohttpClientMockResponse(method, url, json={"data": {"upsertUser": True}})
    key = v.get("teamFid") or v.get("fid")
    if op == "GetPlayerInfo":
        key = v["fid"]
    name = NBN23_FIXTURES.get((op, key))
    if name is None:  # BoxscoresByTeam / MatchBoxscore: not recorded -> GraphQL error
        return AiohttpClientMockResponse(method, url, json={"errors": [{"message": "not recorded"}]})
    response = json.loads((FIX / f"{name}.json").read_text(encoding="utf-8"))["response"]
    return AiohttpClientMockResponse(method, url, json=response)


@pytest.fixture
def nbn23_api(dbb_api):
    dbb_api.post(REFRESH_URL, json={"id_token": "id", "expires_in": "3600", "user_id": "uid"})
    dbb_api.post(LOOKUP_URL, json={"users": [{"localId": "uid", "displayName": "", "emailVerified": True}]})
    dbb_api.post(GRAPHQL_URL, side_effect=_graphql)
    return dbb_api


def _account_entry(hass: HomeAssistant) -> MockConfigEntry:
    entry = MockConfigEntry(
        domain=DOMAIN,
        title="DBB.Scores-Konto",
        unique_id="dbb_scores_account",
        data={
            CONF_ENTRY_TYPE: ENTRY_TYPE_ACCOUNT,
            CONF_API_KEY: "key",
            CONF_EMAIL: "user@example.invalid",
            CONF_REFRESH_TOKEN: "refresh",
            CONF_DEVICE_ID: "device",
        },
    )
    entry.add_to_hass(hass)
    return entry


async def test_without_account_works_as_before(hass: HomeAssistant, dbb_api):
    await _setup(hass, 313156, "Slama Jama U12", {CONF_PLAYER_PERSON_ID: 1090674, CONF_NBN23_PLAYER_FID: "4529452"})
    stats = hass.states.get("sensor.slama_jama_u12_spielerstatistik")
    assert stats.attributes["quelle"] == "DBB (offiziell)"
    paul = hass.states.get("sensor.slama_jama_u12_spieler_schnitt")
    assert float(paul.state) == 10.0 and paul.attributes["quelle"] == "DBB (offiziell)"
    live = hass.states.get("sensor.slama_jama_u12_live_spiel")
    assert live.state == "kein_spiel"
    assert hass.states.get("binary_sensor.slama_jama_u12_spiel_laeuft").state == "off"


async def test_u12_with_account_uses_scoresheet(hass: HomeAssistant, nbn23_api):
    with freeze_time(NOW):
        account = _account_entry(hass)
        assert await hass.config_entries.async_setup(account.entry_id)
    await _setup(hass, 313156, "Slama Jama U12", {CONF_PLAYER_PERSON_ID: 1090674, CONF_NBN23_PLAYER_FID: "4529452"})
    stats = hass.states.get("sensor.slama_jama_u12_spielerstatistik")
    assert stats.attributes["quelle"] == "DBB.Scores (Spielbericht)"
    assert all("Player" not in r["name"] for r in stats.attributes["spieler"])
    paul = hass.states.get("sensor.slama_jama_u12_spieler_schnitt")
    assert float(paul.state) == 13.0
    assert (paul.attributes["punkte"], paul.attributes["spiele"], paul.attributes["freiwuerfe"]) == (65, 5, "1/8")
    assert paul.attributes["statistik_ausstehend"] == []


async def test_u10_with_account_gets_statistics(hass: HomeAssistant, nbn23_api):
    with freeze_time(NOW):
        account = _account_entry(hass)
        assert await hass.config_entries.async_setup(account.entry_id)
    await _setup(hass, 165476, "Slama Jama U10", {CONF_PLAYER_PERSON_ID: 1090674, CONF_NBN23_PLAYER_FID: "4334541"})
    paul = hass.states.get("sensor.slama_jama_u10_spieler_schnitt")
    assert float(paul.state) == 26.3
    assert hass.states.get("sensor.slama_jama_u10_spielerstatistik") is not None
    assert hass.states.get("sensor.slama_jama_u10_live_spiel").state == "kein_spiel"


async def test_account_flow_and_password_reset(hass: HomeAssistant, aioclient_mock):
    aioclient_mock.post(SEND_OOB_URL, json={"email": "user@example.invalid"})
    aioclient_mock.post(SIGN_IN_URL, json={"refreshToken": "refresh", "localId": "uid", "idToken": "id"})
    aioclient_mock.post(REFRESH_URL, json={"id_token": "id", "expires_in": "3600", "user_id": "uid"})
    result = await hass.config_entries.flow.async_init(DOMAIN, context={"source": config_entries.SOURCE_USER})
    result = await hass.config_entries.flow.async_configure(result["flow_id"], {"next_step_id": "account"})
    assert result["type"] is FlowResultType.MENU
    result = await hass.config_entries.flow.async_configure(result["flow_id"], {"next_step_id": "account_reset"})
    result = await hass.config_entries.flow.async_configure(
        result["flow_id"], {CONF_API_KEY: "key", CONF_EMAIL: "user@example.invalid"}
    )
    assert result["step_id"] == "account_login"
    assert "user@example.invalid" in result["description_placeholders"]["reset_note"]
    result = await hass.config_entries.flow.async_configure(
        result["flow_id"], {CONF_API_KEY: "key", CONF_EMAIL: "user@example.invalid", CONF_PASSWORD: "pw"}
    )
    assert result["type"] is FlowResultType.CREATE_ENTRY
    assert result["title"] == "DBB.Scores-Konto"
    data = result["data"]
    assert data[CONF_REFRESH_TOKEN] == "refresh" and CONF_PASSWORD not in data
    assert data[CONF_DEVICE_ID]


async def test_account_flow_wrong_password(hass: HomeAssistant, aioclient_mock):
    aioclient_mock.post(SIGN_IN_URL, status=400, json={"error": {"message": "INVALID_LOGIN_CREDENTIALS"}})
    result = await hass.config_entries.flow.async_init(DOMAIN, context={"source": config_entries.SOURCE_USER})
    result = await hass.config_entries.flow.async_configure(result["flow_id"], {"next_step_id": "account"})
    result = await hass.config_entries.flow.async_configure(result["flow_id"], {"next_step_id": "account_login"})
    result = await hass.config_entries.flow.async_configure(
        result["flow_id"], {CONF_API_KEY: "key", CONF_EMAIL: "user@example.invalid", CONF_PASSWORD: "bad"}
    )
    assert result["errors"] == {"base": "invalid_auth"}


async def test_rejected_refresh_token_starts_reauth(hass: HomeAssistant, aioclient_mock):
    aioclient_mock.post(REFRESH_URL, status=400, json={"error": {"message": "INVALID_REFRESH_TOKEN"}})
    entry = _account_entry(hass)
    assert not await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()
    assert entry.state is config_entries.ConfigEntryState.SETUP_ERROR
    flows = hass.config_entries.flow.async_progress()
    assert any(f["context"]["source"] == config_entries.SOURCE_REAUTH for f in flows)


async def test_options_flow_sets_nbn23_player(hass: HomeAssistant, dbb_api):
    entry = await _setup(hass, 313156, "Slama Jama U12")
    result = await hass.config_entries.options.async_init(entry.entry_id)
    with freeze_time(NOW):
        result = await hass.config_entries.options.async_configure(
            result["flow_id"], {CONF_PLAYER_PERSON_ID: 1090674, CONF_NBN23_PLAYER_FID: " 4529452 "}
        )
        await hass.async_block_till_done()
    assert entry.options == {CONF_PLAYER_PERSON_ID: 1090674, CONF_NBN23_PLAYER_FID: "4529452"}
