"""DBB.Scores (NBN23) parsing, statistics, live state and windows (HA-free).

Fixtures ``nbn23_*_2026-12-13.json`` were recorded with the app on
2026-12-13 13:56 (sanitized: no tokens, no photos). ``nbn23_live_*`` were
recorded during a real live game 2026-12-13 14:14-14:25 (player names
removed). ``BoxscoresByTeam`` answers are not recorded; the tests build them
in the shape of the app's query (``nbn23_queries.py``).
"""

import datetime as dt
import importlib.util
import json
import sys

import pytest

from conftest import FIXTURES, ROOT, TZ, U10_TEAM, U12_LIGA, U12_TEAM, load

_spec = importlib.util.spec_from_file_location(
    "dbb_nbn23_logic", ROOT / "custom_components" / "dbb_basketball" / "nbn23_logic.py"
)
nl = importlib.util.module_from_spec(_spec)
sys.modules["dbb_nbn23_logic"] = nl
_spec.loader.exec_module(nl)

U12_FID, U10_FID = "446829", "459975"
PAUL_U12, PAUL_U10 = "4529452", "4334541"


def nbn(name: str) -> dict:
    return json.loads((FIXTURES / f"nbn23_{name}_2026-12-13.json").read_text(encoding="utf-8"))["response"]


@pytest.fixture
def u12_team():
    return nbn(f"team_53840_{U12_FID}")


@pytest.fixture
def u12_schedule():
    return nbn(f"schedule_53840_{U12_FID}")


def test_fixtures_have_no_secrets():
    for path in FIXTURES.glob("nbn23_*.json"):
        text = path.read_text(encoding="utf-8")
        for needle in ("eyJ", "AIza", "refreshToken", "idToken", "@", "nbn23-avatars"):
            assert needle not in text, (path.name, needle)
        data = json.loads(text)
        assert '"photo": "' not in json.dumps(data["response"])


def test_round_half_up():
    assert nl.round1(26.25) == 26.3
    assert nl.round1(13) == 13.0
    assert nl.round1(2.3333333) == 2.3
    assert nl.round1(None) is None


def test_anonymous_names():
    assert nl.is_anonymous("", "Player")
    assert nl.is_anonymous(" ", " Player")
    assert nl.is_anonymous(None, None)
    assert not nl.is_anonymous("Paul", "Leinmüller")


def test_season_team_id_from_dbb_schedule():
    raw = load(f"spielplan_{U12_LIGA}")["matches"]
    assert nl.season_team_id(raw, U12_TEAM) == U12_FID
    raw10 = load("spielplan_53867")["matches"]
    assert nl.season_team_id(raw10, U10_TEAM) == U10_FID
    assert nl.season_team_id(raw, 1) is None


def test_latest_closed_match(u12_schedule):
    matches = nl.schedule_matches(u12_schedule)
    latest = nl.latest_closed(matches)
    assert latest["fid"] == "2909589"
    assert nl.is_home(latest, U12_FID)
    assert len(nl.closed_matches(matches)) == 7


def _box(players_home, players_away=()):
    def side(players):
        return {
            "players": [
                {"player": {"fid": fid, "name": n, "lastName": ln, "number": num}, "stats": {"points": pts}}
                for fid, n, ln, num, pts in players
            ]
        }

    return {"data": {"matchBy": {"boxscore": {"homeTeam": side(players_home), "awayTeam": side(players_away)}}}}


def _teamboxscores(rows):
    keys = ("playerFid", "games", "points", "outArcThrowsMade", "freeThrowsMade", "freeThrowsFailed", "fouls")
    return {"data": {"teamBoxscores": [dict(zip(keys, r)) for r in rows]}}


def test_statistics_from_boxscores(u12_team, u12_schedule):
    boxscores = _teamboxscores(
        [
            (PAUL_U12, 5, 65, 6, 1, 7, 9),
            ("4474015", 5, 14, 0, 2, 2, 3),  # Anastasiia Pianykh
            ("4473928", 4, 45, 1, 3, 1, 2),  # Paul Leberle
            ("4334645", 6, 14, 0, 0, 0, 1),  # anonymous ("" / "Player")
            ("4334647", 2, 4, 0, 0, 1, 0),  # anonymous
            ("4473923", 0, 0, 0, 0, 0, 0),  # 0 games: omitted
        ]
    )
    last_box = nl.boxscore_players(
        _box([(PAUL_U12, "Paul", "Leinmüller", "15", 25), ("4334645", "", "Player", "7", 2)]), home=True
    )
    stats = nl.build_statistics(u12_team, boxscores, u12_schedule, last_box, PAUL_U12, TZ)
    assert stats["quelle"] == "DBB.Scores (Spielbericht)"
    assert stats["spiele_mit_statistik"] == 7
    assert stats["stand"] == "2026-12-13"
    assert stats["ausstehend"] == 0 and stats["ausstehend_spiele"] == []
    names = [r["name"] for r in stats["spieler"]]
    assert names == ["Paul Leinmüller", "Paul Leberle", "Anastasiia Pianykh", "Anonyme Spieler"]
    paul = stats["spieler"][0]
    assert paul["platz"] == 1 and paul["ist_spieler"]
    assert (paul["spiele"], paul["punkte"], paul["schnitt"]) == (5, 65, 13.0)
    assert (paul["dreier"], paul["freiwuerfe"], paul["fouls"], paul["nummer"]) == (6, "1/8", 9, "15")
    anon = stats["spieler"][-1]
    assert anon["platz"] is None and anon["nummer"] is None and anon["player_id"] is None
    assert (anon["punkte"], anon["spiele"], anon["freiwuerfe"]) == (18, 6, "0/1")
    assert stats["letztes_spiel_punkte"] == 25
    assert stats["letztes_spiel_status"] == "erfasst"
    assert stats["letztes_spiel_datum"] == "2026-12-13"


def test_statistics_without_boxscores_use_team_averages(u12_team, u12_schedule):
    stats = nl.build_statistics(u12_team, None, u12_schedule, None, PAUL_U12, TZ)
    rows = {r["name"]: r for r in stats["spieler"]}
    assert "Emil Stingl" not in rows  # 0 games
    assert rows["Anastasiia Pianykh"]["punkte"] == 14  # 5 x 2.8
    assert rows["Anastasiia Pianykh"]["freiwuerfe"] is None
    assert rows["Anonyme Spieler"]["punkte"] == 81  # 6 x 2.33 + 3 x 17 + 4 x 4
    assert rows["Anonyme Spieler"]["spiele"] == 6
    assert all("Player" not in name for name in rows)
    assert stats["letztes_spiel_punkte"] is None and stats["letztes_spiel_status"] is None


def test_statistics_bad_shape():
    with pytest.raises(ValueError):
        nl.build_statistics({"data": {"team": []}}, None, None, None, None, TZ)


def test_player_summary_u12(u12_team, u12_schedule):
    stats = nl.build_statistics(u12_team, None, u12_schedule, None, PAUL_U12, TZ)
    info = nl.player_summary(stats, nbn(f"playerinfo_53840_{PAUL_U12}"), PAUL_U12, 1090674)
    assert info["schnitt"] == 13.0
    assert (info["punkte"], info["spiele"], info["dreier"], info["freiwuerfe"], info["fouls"]) == (65, 5, 6, "1/8", 9)
    assert info["name"] == "Paul Leinmüller" and info["person_id"] == 1090674
    assert info["player_id"] == PAUL_U12 and info["quelle"] == "DBB.Scores (Spielbericht)"
    assert info["statistik_ausstehend"] == []


def test_player_summary_u10_rounds_half_up():
    team = nbn(f"team_53867_{U10_FID}")
    schedule = nbn(f"schedule_53867_{U10_FID}")
    stats = nl.build_statistics(team, None, schedule, None, PAUL_U10, TZ)
    info = nl.player_summary(stats, nbn(f"playerinfo_53867_{PAUL_U10}"), PAUL_U10, None)
    assert info["schnitt"] == 26.3
    assert (info["punkte"], info["spiele"]) == (105, 4)


def test_player_summary_not_found(u12_team, u12_schedule):
    stats = nl.build_statistics(u12_team, None, u12_schedule, None, "999", TZ)
    info = nl.player_summary(stats, {"data": {"player": None}}, "999", None)
    assert info["hinweis"] == "Spieler nicht gefunden" and info["schnitt"] is None


# --------------------------------------------------------------------------- live


KICKOFF = dt.datetime(2027, 1, 23, 12, 30, tzinfo=TZ)


@pytest.mark.parametrize(
    ("raw", "state"),
    [
        (None, "kein_spiel"),
        ("NOT_STARTED", "vor_spiel"),
        ("IN_PROGRESS", "laeuft"),
        ("SOMETHING_NEW", "laeuft"),
        ("break", "laeuft"),
        ("CLOSED", "beendet"),
        ("CANCELLED", "kein_spiel"),
    ],
)
def test_live_state(raw, state):
    assert nl.live_state(raw, None, KICKOFF) == state


def test_live_state_finished_only_two_hours():
    assert nl.live_state("CLOSED", KICKOFF, KICKOFF + dt.timedelta(hours=1)) == "beendet"
    assert nl.live_state("CLOSED", KICKOFF, KICKOFF + dt.timedelta(hours=3)) == "kein_spiel"


def test_live_window():
    games = [(1, KICKOFF), (2, KICKOFF + dt.timedelta(days=7))]
    assert nl.live_window_game(games, KICKOFF - dt.timedelta(minutes=61)) is None
    assert nl.live_window_game(games, KICKOFF - dt.timedelta(minutes=60)) == (1, KICKOFF)
    assert nl.live_window_game(games, KICKOFF + dt.timedelta(hours=3)) == (1, KICKOFF)
    assert nl.live_window_game(games, KICKOFF + dt.timedelta(hours=3, seconds=1)) is None
    assert nl.live_window_game(games, KICKOFF + dt.timedelta(hours=1), done={1}) is None


def test_live_interval():
    games = [(1, KICKOFF)]
    assert nl.next_live_interval(games, KICKOFF, True) == dt.timedelta(seconds=60)
    # far away: at most 6 h; close: until the window starts (kickoff - 60 min)
    assert nl.next_live_interval(games, KICKOFF - dt.timedelta(days=2), False) == dt.timedelta(hours=6)
    assert nl.next_live_interval(games, KICKOFF - dt.timedelta(hours=2), False) == dt.timedelta(hours=1)
    assert nl.next_live_interval(games, KICKOFF - dt.timedelta(minutes=60, seconds=10), False) == dt.timedelta(seconds=60)
    # after the game: wake up when "beendet" ends
    after = KICKOFF + dt.timedelta(hours=2)
    assert nl.next_live_interval(games, after, False, after + dt.timedelta(minutes=90), done={1}) == dt.timedelta(minutes=90)
    assert nl.next_live_interval([], after, False) == dt.timedelta(hours=6)


def test_pre_game_interval():
    # every 10 min until kickoff - 5 min, then every 60 s
    assert nl.pre_game_interval(KICKOFF, KICKOFF - dt.timedelta(minutes=60)) == dt.timedelta(minutes=10)
    assert nl.pre_game_interval(KICKOFF, KICKOFF - dt.timedelta(minutes=12)) == dt.timedelta(minutes=7)
    assert nl.pre_game_interval(KICKOFF, KICKOFF - dt.timedelta(minutes=5, seconds=20)) == dt.timedelta(seconds=60)
    assert nl.pre_game_interval(KICKOFF, KICKOFF - dt.timedelta(minutes=5)) == dt.timedelta(seconds=60)
    assert nl.pre_game_interval(KICKOFF, KICKOFF + dt.timedelta(minutes=1)) == dt.timedelta(seconds=60)


def test_window_times():
    before = nl.window_times(KICKOFF, KICKOFF - dt.timedelta(minutes=42), "vor_spiel", None)
    assert before == {
        "anpfiff": KICKOFF.isoformat(),
        "sekunden_bis_anpfiff": 42 * 60,
        "beendet_um": None,
        "ausblenden_um": None,
    }
    end = KICKOFF + dt.timedelta(minutes=75)
    after = nl.window_times(KICKOFF, end + dt.timedelta(minutes=3), "beendet", end)
    assert after["sekunden_bis_anpfiff"] is None
    assert after["beendet_um"] == end.isoformat()
    assert after["ausblenden_um"] == (end + dt.timedelta(minutes=90)).isoformat()


def test_finished_shown_90_minutes():
    end = KICKOFF + dt.timedelta(minutes=75)
    assert nl.live_state("FINISHED", end, end + dt.timedelta(minutes=90)) == "beendet"
    assert nl.live_state("FINISHED", end, end + dt.timedelta(minutes=91)) == "kein_spiel"


def _jwt(claims: dict) -> str:
    import base64

    def enc(obj):
        return base64.urlsafe_b64encode(json.dumps(obj).encode()).decode().rstrip("=")

    return f"{enc({'alg': 'RS256'})}.{enc(claims)}.c2ln"


def test_token_expiry():
    assert nl.token_expiry(_jwt({"exp": 1765634400, "sub": "x"})) == 1765634400.0
    assert nl.token_expiry(None) is None
    assert nl.token_expiry("not-a-jwt") is None
    assert nl.token_expiry("a.%%%.c") is None
    assert nl.token_expiry(_jwt({"sub": "x"})) is None


def test_body_excerpt_and_backoff():
    html = "<html><head>\n<title>502 Server Error</title>\n</head>" + "x" * 500
    excerpt = nl.body_excerpt(html)
    assert excerpt.startswith("<html><head> <title>502 Server Error</title>")
    assert len(excerpt) == 200
    assert nl.body_excerpt("") == "" and nl.body_excerpt(None) == ""
    # 1, 5, 15 min, then hourly
    assert [nl.backoff_delay(n) for n in (1, 2, 3, 4, 9)] == [60, 300, 900, 3600, 3600]


# Real live game 2026-12-13 (U14 Puchheim 46ers vs SV Mammendorf 2), free account.
LIVE_MATCH = "2909730"
PUCHHEIM, MAMMENDORF = "446644", "460008"
PUCHHEIM_12 = "4452063"  # number 12: 10 points, 3 fouls after period 3


def live(name):
    return nbn(f"live_{name}")


def test_live_fixtures_use_the_queries_of_the_integration():
    nq = _load_queries()
    for name in ("match_live_2909730", "match_finished_2909730", "match_closed_2909730", "match_2909730"):
        raw = json.loads((FIXTURES / f"nbn23_live_{name}_2026-12-13.json").read_text(encoding="utf-8"))
        assert raw["query"].strip() == nq.MATCH.strip()
        assert raw["variables"] == {"matchFid": LIVE_MATCH, "projectKey": "dbbBY", "lang": "en"}
    for name in ("boxscore_2909730", "boxscore_2909730_p1", "boxscore_finished_p3_2909730"):
        raw = json.loads((FIXTURES / f"nbn23_live_{name}_2026-12-13.json").read_text(encoding="utf-8"))
        assert raw["query"].strip() == nq.MATCH_BOXSCORE.strip()
    # The app's MatchBoxscore query has fouls for each player (the v0.4.0 note was wrong).
    assert "fouls" in nq.MATCH_BOXSCORE
    assert not hasattr(nq, "MATCHES_STATUS")  # unverified MatchesStatus is gone


def _load_queries():
    spec = importlib.util.spec_from_file_location(
        "dbb_nbn23_queries", ROOT / "custom_components" / "dbb_basketball" / "nbn23_queries.py"
    )
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def test_format_clock():
    assert nl.format_clock(217000) == "3:37"
    assert nl.format_clock(48000) == "0:48"
    assert nl.format_clock(600000) == "10:00"
    assert nl.format_clock(0) is None
    assert nl.format_clock(None) is None
    assert nl.format_clock("x") is None


def test_live_state_real_statuses():
    assert nl.live_state("NOT_STARTED", None, KICKOFF) == "vor_spiel"
    assert nl.live_state("LIVE", None, KICKOFF) == "laeuft"
    assert nl.live_state("FINISHED", None, KICKOFF) == "beendet"
    assert nl.live_state("CLOSED", None, KICKOFF) == "beendet"


def test_live_attributes_live_period_4():
    match = nl.match_entry(live("match_live_2909730"))
    box = live("boxscore_2909730")
    players = nl.boxscore_players(box, nl.is_home(match, PUCHHEIM))
    attrs = nl.live_attributes(match, PUCHHEIM, players, PUCHHEIM_12, nl.boxscore_completed_periods(box))
    assert nl.live_state(nl.status_of(match), None, KICKOFF) == "laeuft"
    assert attrs["status_roh"] == "LIVE"
    assert attrs["heimspiel"] is True and attrs["gegner"] == "SV Mammendorf 2"
    assert attrs["spielstand"] == "59:38"
    assert attrs["viertel"] == 4
    assert attrs["restzeit"] == "3:37" and attrs["zeit"] == 217000
    assert attrs["viertel_text"] == "Viertel 4 · 3:37"
    assert attrs["abgeschlossene_viertel"] == 3 and attrs["stand_nach_viertel"] == 3
    assert attrs["periodenzahl"] == 4
    assert attrs["viertel_ergebnisse"] == [
        {"viertel": 1, "eigene": 21, "gegner": 6},
        {"viertel": 2, "eigene": 18, "gegner": 16},
        {"viertel": 3, "eigene": 20, "gegner": 16},
    ]
    assert attrs["spieler_punkte"] == 10 and attrs["spieler_fouls"] == 3


def test_live_attributes_same_live_state_fixture():
    a = nl.live_attributes(nl.match_entry(live("match_2909730")), PUCHHEIM, None, None)
    assert a["status_roh"] == "LIVE" and a["spielstand"] == "59:38" and a["stand_nach_viertel"] == 3


def test_live_attributes_away_side():
    match = nl.match_entry(live("match_live_2909730"))
    box = live("boxscore_2909730")
    players = nl.boxscore_players(box, nl.is_home(match, MAMMENDORF))
    attrs = nl.live_attributes(match, MAMMENDORF, players, "4449538", 3)
    assert attrs["heimspiel"] is False and attrs["gegner"] == "Puchheim 46ers"
    assert attrs["spielstand"] == "38:59"
    assert attrs["viertel_ergebnisse"][0] == {"viertel": 1, "eigene": 6, "gegner": 21}
    assert attrs["spieler_punkte"] == 4 and attrs["spieler_fouls"] == 2


def test_live_attributes_finished_and_closed():
    for name, raw in (("match_finished_2909730", "FINISHED"), ("match_closed_2909730", "CLOSED")):
        match = nl.match_entry(live(name))
        attrs = nl.live_attributes(match, PUCHHEIM, None, PUCHHEIM_12)
        assert nl.live_state(nl.status_of(match), None, KICKOFF) == "beendet"
        assert attrs["status_roh"] == raw
        assert attrs["spielstand"] == "87:50"
        assert len(attrs["viertel_ergebnisse"]) == 4
        assert attrs["viertel_ergebnisse"][3] == {"viertel": 4, "eigene": 28, "gegner": 12}
        assert attrs["abgeschlossene_viertel"] == 4 and attrs["stand_nach_viertel"] == 4
        assert attrs["restzeit"] is None and attrs["viertel_text"] == "Ende"
        # player not in a box score -> None
        assert attrs["spieler_punkte"] is None and attrs["spieler_fouls"] is None


def test_live_attributes_player_not_in_boxscore():
    match = nl.match_entry(live("match_live_2909730"))
    players = nl.boxscore_players(live("boxscore_2909730"), True)
    attrs = nl.live_attributes(match, PUCHHEIM, players, "999")
    assert attrs["spieler_punkte"] is None and attrs["spieler_fouls"] is None


def test_live_attributes_not_started():
    match = {
        "fid": "1",
        "homeTeam": {"id": PUCHHEIM, "name": "A"},
        "awayTeam": {"id": MAMMENDORF, "name": "B"},
        "scores": {"total": {"homeScore": 0, "awayScore": 0}, "partials": []},
        "timeStatus": {"status": "NOT_STARTED", "period": 0, "time": 0},
        "events": [],
    }
    attrs = nl.live_attributes(match, PUCHHEIM, None, None)
    assert attrs["viertel_text"] is None and attrs["restzeit"] is None
    assert attrs["abgeschlossene_viertel"] == 0 and attrs["stand_nach_viertel"] is None


def test_boxscore_whole_game_and_per_period():
    whole = live("boxscore_2909730")
    p1 = live("boxscore_2909730_p1")
    p3 = live("boxscore_finished_p3_2909730")
    assert nl.boxscore_completed_periods(whole) == 3
    assert nl.boxscore_completed_periods(p1) == 3
    assert nl.boxscore_completed_periods(p3) == 4
    home = {p["fid"]: p for p in nl.boxscore_players(whole, True)}
    assert sum(p["points"] for p in home.values()) == 59
    assert home[PUCHHEIM_12]["points"] == 10 and home[PUCHHEIM_12]["fouls"] == 3
    home_p1 = {p["fid"]: p for p in nl.boxscore_players(p1, True)}
    assert sum(p["points"] for p in home_p1.values()) == 21
    assert home_p1[PUCHHEIM_12]["points"] == 4 and home_p1[PUCHHEIM_12]["fouls"] == 0
    assert sum(p["points"] for p in nl.boxscore_players(p3, True)) == 20
    assert sum(p["fouls"] for p in nl.boxscore_players(whole, False)) > 0
    assert nl.boxscore_completed_periods(None) is None


def test_live_change_detection():
    live_m = nl.match_entry(live("match_live_2909730"))
    same_m = nl.match_entry(live("match_2909730"))
    fin_m = nl.match_entry(live("match_finished_2909730"))
    closed_m = nl.match_entry(live("match_closed_2909730"))
    k_live = nl.live_change_key(live_m, 3)
    assert k_live == (3, "LIVE", 59, 38)
    # clock ticking in period 4 (same periods, status, score): no new parse
    assert nl.live_change_key(same_m, 3) == k_live
    assert not nl.boxscore_needs_parse(nl.live_change_key(same_m, 3), k_live, True)
    assert nl.boxscore_needs_parse(k_live, k_live, False)  # nothing parsed yet
    assert nl.boxscore_needs_parse(k_live, None, False)
    k_fin = nl.live_change_key(fin_m, 4)
    assert k_fin == (4, "FINISHED", 87, 50)
    assert nl.boxscore_needs_parse(k_fin, k_live, True)
    assert nl.boxscore_needs_parse(nl.live_change_key(closed_m, 4), k_fin, True)  # status only


def test_stats_trigger_at_finished_and_closed():
    assert nl.stats_trigger("NOT_STARTED") is None
    assert nl.stats_trigger("LIVE") is None
    assert nl.stats_trigger(None) is None
    assert nl.stats_trigger("FINISHED") == "FINISHED"
    assert nl.stats_trigger("CLOSED") == "CLOSED"
    assert nl.is_closed_status("CLOSED") and not nl.is_closed_status("FINISHED")
    statuses = [nl.status_of(nl.match_entry(live(n))) for n in ("match_live_2909730", "match_finished_2909730", "match_closed_2909730")]
    assert [nl.stats_trigger(s) for s in statuses] == [None, "FINISHED", "CLOSED"]


def test_match_entry_missing():
    assert nl.match_entry(None) is None
    assert nl.match_entry({"data": {"matchBy": []}}) is None


def test_boxscore_players_missing():
    assert nl.boxscore_players({"data": {"matchBy": {"boxscore": None}}}, True) is None
    assert nl.boxscore_players(None, True) is None


# --------------------------------------------------------------------------- app headers / device registration (v0.4.3)


def test_request_headers_match_the_app():
    h = nl.request_headers("tok", "1e0d3836-aaaa-bbbb-cccc-0123456789ab", "uid1")
    assert list(h) == [
        "x-package-name",
        "Accept",
        "x-user-premium",
        "Authorization",
        "Accept-Encoding",
        "Accept-Language",
        "Content-Type",
        "User-Agent",
        "x-device-id",
        "Connection",
        "x-package-version",
    ]
    assert h["x-package-name"] == "com.nbn23.germanapp"
    assert h["Accept"] == "*/*"
    assert h["x-user-premium"] == "false"
    assert h["Authorization"] == "Bearer tok"
    assert h["Accept-Encoding"] == "gzip, deflate, br"
    assert h["Accept-Language"] == "en-US,en;q=0.9"
    assert h["Content-Type"] == "application/json"
    assert h["User-Agent"] == "com.nbn23.germanapp/2.17.0 (uid=uid1)"
    assert h["x-device-id"] == "1E0D3836-AAAA-BBBB-CCCC-0123456789AB"
    assert h["Connection"] == "keep-alive"
    assert h["x-package-version"] == "2.17.0"
    assert "x-set-device-id" not in h and "x-platform" not in h
    assert nl.request_headers("t", "d", "u", brotli=False)["Accept-Encoding"] == "gzip, deflate"


def test_request_headers_for_device_registration():
    h = nl.request_headers("tok", "abc", "uid1", set_device=True)
    assert h["x-set-device-id"] == "true"
    assert "x-user-premium" not in h
    assert h["x-device-id"] == "ABC"


def test_create_user_variables():
    v = nl.create_user_variables("Max M", "max@example.invalid", False)["user"]
    assert v == {
        "name": "Max M",
        "email": "max@example.invalid",
        "provider": "CUSTOM",
        "pushToken": None,
        "appVersion": "2.17.0",
        "language": "EN",
        "platform": "IOS",
        "platformVersion": "27.2",
        "emailVerified": False,
        "privacyPolicy": True,
        "businessCommunications": False,
        "dataTransfer": False,
        "marketingSegmentation": False,
    }
    fallback = nl.create_user_variables(None, " max@example.invalid ", None)["user"]
    assert fallback["name"] == "max" and fallback["email"] == "max@example.invalid"
    assert fallback["emailVerified"] is True


def test_needs_device_registration_and_upsert_ok():
    assert not nl.needs_device_registration(502, None)  # v0.4.4: 502 = User-Agent, not the device
    assert nl.needs_device_registration(403, {"message": "user-concurrency"})
    assert not nl.needs_device_registration(403, {"message": "forbidden"})
    assert not nl.needs_device_registration(401, None)
    assert not nl.needs_device_registration(200, {"data": {}})
    assert nl.upsert_user_ok({"data": {"upsertUser": True}})
    assert not nl.upsert_user_ok({"data": {"upsertUser": False}})
    assert not nl.upsert_user_ok({"errors": [{"message": "x"}]})
    assert not nl.upsert_user_ok(None)


# --------------------------------------------------------------------------- own session, User-Agent on the wire (v0.4.4)


def test_sent_headers_check_names_only():
    names, ok = nl.sent_headers_check({"Authorization": "Bearer secret", "user-agent": "com.nbn23.germanapp/2.17.0 (uid=x)"})
    assert names == ["Authorization", "user-agent"] and ok
    assert "secret" not in " ".join(names)
    assert nl.sent_headers_check({"User-Agent": "HomeAssistant/2026.12.2 aiohttp/3.13"})[1] is False
    assert nl.sent_headers_check({})[1] is False


def _load_nbn23_client():
    """nbn23.py (HA-free) with its relative imports, without the package __init__ (needs HA)."""
    import types

    pkg_dir = ROOT / "custom_components" / "dbb_basketball"
    if "dbb_pkg.nbn23" in sys.modules:
        return sys.modules["dbb_pkg.nbn23"]
    pkg = types.ModuleType("dbb_pkg")
    pkg.__path__ = [str(pkg_dir)]
    sys.modules["dbb_pkg"] = pkg
    spec = importlib.util.spec_from_file_location("dbb_pkg.nbn23", pkg_dir / "nbn23.py")
    mod = importlib.util.module_from_spec(spec)
    sys.modules["dbb_pkg.nbn23"] = mod
    spec.loader.exec_module(mod)
    return mod


@pytest.mark.skipif(sys.version_info < (3, 11), reason="nbn23.py uses asyncio.timeout (Python 3.11+, as HA)")
def test_request_through_the_account_session_carries_the_app_user_agent(monkeypatch, caplog):
    """A GraphQL call through the integration's own session puts the app's User-Agent on the wire."""
    import asyncio
    import logging
    import time

    pytest.importorskip("aiohttp")
    from aiohttp import web

    client = _load_nbn23_client()
    seen = []

    async def graphql(request):
        seen.append(dict(request.headers))
        return web.json_response({"data": {"teamSchedule": []}})

    async def run():
        app = web.Application()
        app.router.add_post("/graphql", graphql)
        runner = web.AppRunner(app)
        await runner.setup()
        site = web.TCPSite(runner, "127.0.0.1", 0)
        await site.start()
        port = site._server.sockets[0].getsockname()[1]
        monkeypatch.setattr(client, "GRAPHQL_URL", f"http://127.0.0.1:{port}/graphql")
        account = client.Nbn23Account(client.create_session(), "key", "refresh", "1e0d3836-aaaa-bbbb-cccc-0123456789ab")
        account._id_token, account._expires, account._uid = "tok", time.monotonic() + 3600, "uid1"
        try:
            payload = await account.team_schedule("53840", "446829")
        finally:
            await account.async_close()
            await runner.cleanup()
        assert account._session.closed
        return payload

    with caplog.at_level(logging.DEBUG, logger=client.__name__):
        assert asyncio.run(run()) == {"data": {"teamSchedule": []}}
    assert len(seen) == 1
    sent = seen[0]
    assert sent["User-Agent"] == "com.nbn23.germanapp/2.17.0 (uid=uid1)"
    assert sent["x-device-id"] == "1E0D3836-AAAA-BBBB-CCCC-0123456789AB"
    assert sent["x-package-name"] == "com.nbn23.germanapp" and "x-set-device-id" not in sent
    trace = [r.getMessage() for r in caplog.records if "request headers sent" in r.getMessage()]
    assert trace and trace[0].endswith("User-Agent starts with the app's: True")
    assert "tok" not in trace[0] and "uid1" not in trace[0] and "1E0D3836" not in trace[0]


def test_graphql_ssl_contexts_set_the_cipher_list_and_the_tls12_fallback(monkeypatch):
    """The GraphQL client gets its own contexts: cipher list DEFAULT, then DEFAULT + TLS 1.2 max."""
    import ssl

    client = _load_nbn23_client()
    real = client.build_graphql_ssl_contexts()
    assert len(real) == 2 and all(isinstance(ctx, ssl.SSLContext) for ctx in real)
    assert real[1].maximum_version == ssl.TLSVersion.TLSv1_2
    assert all(ctx.verify_mode == ssl.CERT_REQUIRED and ctx.check_hostname for ctx in real)

    calls = []

    class FakeContext:
        maximum_version = None

        def set_ciphers(self, ciphers):
            calls.append((id(self), ciphers))

    monkeypatch.setattr(client.ssl, "create_default_context", FakeContext)
    primary, fallback = client.build_graphql_ssl_contexts()
    assert calls == [(id(primary), "DEFAULT"), (id(fallback), "DEFAULT")]
    assert primary.maximum_version is None
    assert fallback.maximum_version == ssl.TLSVersion.TLSv1_2


class _FakeResponse:
    def __init__(self, status, text, content_type):
        self.status = status
        self._text = text
        self.headers = {"Content-Type": content_type}

    async def text(self):
        return self._text


class _FakeSession:
    """Answers per SSL context: ``answers[ctx]`` = (status, body, content type)."""

    closed = False

    def __init__(self, answers):
        self.answers = answers
        self.sent = []  # (operation, ssl context)

    async def post(self, url, json=None, headers=None, ssl=None, **_kwargs):
        self.sent.append((json["operationName"], ssl))
        return _FakeResponse(*self.answers[ssl])


HTML_502 = (502, "<!doctype html><title>502 Bad Gateway</title>", "text/html")
OK_SCHEDULE = (200, '{"data": {"teamSchedule": []}}', "application/json")


def _account_with(client, session):
    import time

    account = client.Nbn23Account(
        session, "key", "refresh", "1e0d3836-aaaa-bbbb-cccc-0123456789ab", graphql_ssl=["ctx_default", "ctx_tls12"]
    )
    account._id_token, account._expires, account._uid = "SECRET-ID-TOKEN", time.monotonic() + 3600, "uid1"
    return account


@pytest.mark.skipif(sys.version_info < (3, 11), reason="nbn23.py uses asyncio.timeout (Python 3.11+, as HA)")
def test_graphql_uses_the_cipher_context_and_falls_back_to_tls12_on_html_502(caplog):
    """HTML 502 with the first context → one retry with the TLS 1.2 context, which is then kept."""
    import asyncio
    import logging

    client = _load_nbn23_client()
    session = _FakeSession({"ctx_default": HTML_502, "ctx_tls12": OK_SCHEDULE})

    async def run():
        account = _account_with(client, session)
        first = await account.team_schedule("53840", "446829")
        second = await account.team_schedule("53840", "446829")
        return first, second

    with caplog.at_level(logging.INFO, logger=client.__name__):
        assert asyncio.run(run()) == ({"data": {"teamSchedule": []}},) * 2
    assert [ctx for _op, ctx in session.sent] == ["ctx_default", "ctx_tls12", "ctx_tls12"]
    info = [r.getMessage() for r in caplog.records if r.levelno == logging.INFO and "SSL context" in r.getMessage()]
    assert info == ["DBB.Scores GraphQL calls use the SSL context: cipher list DEFAULT, TLS 1.2 max"]
    warn = [r.getMessage() for r in caplog.records if r.levelno == logging.WARNING]
    assert len(warn) == 1 and "HTTP 502" in warn[0] and "SSL context cipher list DEFAULT," in warn[0]
    assert "SECRET-ID-TOKEN" not in " ".join(warn)


@pytest.mark.skipif(sys.version_info < (3, 11), reason="nbn23.py uses asyncio.timeout (Python 3.11+, as HA)")
def test_graphql_keeps_the_cipher_context_when_it_works(caplog):
    import asyncio
    import logging

    client = _load_nbn23_client()
    session = _FakeSession({"ctx_default": OK_SCHEDULE, "ctx_tls12": HTML_502})

    async def run():
        account = _account_with(client, session)
        await account.team_schedule("53840", "446829")
        await account.team_schedule("53840", "446829")

    with caplog.at_level(logging.INFO, logger=client.__name__):
        asyncio.run(run())
    assert [ctx for _op, ctx in session.sent] == ["ctx_default", "ctx_default"]
    info = [r.getMessage() for r in caplog.records if r.levelno == logging.INFO and "SSL context" in r.getMessage()]
    assert info == ["DBB.Scores GraphQL calls use the SSL context: cipher list DEFAULT"]


@pytest.mark.skipif(sys.version_info < (3, 11), reason="nbn23.py uses asyncio.timeout (Python 3.11+, as HA)")
def test_html_502_with_both_contexts_logs_both_and_never_registers(monkeypatch, caplog):
    """Both contexts 502: one warning per context, back to the first context, no CreateUser, backoff."""
    import asyncio
    import logging

    client = _load_nbn23_client()
    session = _FakeSession({"ctx_default": HTML_502, "ctx_tls12": HTML_502})
    holder = {}

    async def no_refresh(force=False):
        return "SECRET-ID-TOKEN"

    async def run():
        account = holder["account"] = _account_with(client, session)
        monkeypatch.setattr(account, "_ensure_token", no_refresh)
        await account.team_schedule("53840", "446829")

    with caplog.at_level(logging.INFO, logger=client.__name__):
        with pytest.raises(client.Nbn23HttpError):
            asyncio.run(run())
    account = holder["account"]
    ops = [op for op, _ctx in session.sent]
    assert "CreateUser" not in ops
    assert [ctx for _op, ctx in session.sent][:2] == ["ctx_default", "ctx_tls12"]
    assert account.ssl_label == "cipher list DEFAULT"
    warn = [r.getMessage() for r in caplog.records if r.levelno == logging.WARNING]
    assert any("SSL context cipher list DEFAULT, ID" in w for w in warn)
    assert any("SSL context cipher list DEFAULT, TLS 1.2 max" in w for w in warn)
    assert account.retry_in > 0
