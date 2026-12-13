"""DBB.Scores (NBN23) parsing, statistics, live state and windows (HA-free).

Fixtures ``nbn23_*_2026-12-13.json`` were recorded with the app on
2026-12-13 13:56 (sanitized: no tokens, no photos). ``BoxscoresByTeam`` and
``MatchBoxscore`` answers are not recorded; the tests build them in the
shape of the app's query (``nbn23_queries.py``).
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
    assert nl.live_window_game(games, KICKOFF - dt.timedelta(minutes=16)) is None
    assert nl.live_window_game(games, KICKOFF - dt.timedelta(minutes=15)) == (1, KICKOFF)
    assert nl.live_window_game(games, KICKOFF + dt.timedelta(hours=3)) == (1, KICKOFF)
    assert nl.live_window_game(games, KICKOFF + dt.timedelta(hours=3, seconds=1)) is None
    assert nl.live_window_game(games, KICKOFF + dt.timedelta(hours=1), done={1}) is None


def test_live_interval():
    games = [(1, KICKOFF)]
    assert nl.next_live_interval(games, KICKOFF, True) == dt.timedelta(seconds=60)
    # far away: at most 6 h; close: until the window starts (kickoff - 15 min)
    assert nl.next_live_interval(games, KICKOFF - dt.timedelta(days=2), False) == dt.timedelta(hours=6)
    assert nl.next_live_interval(games, KICKOFF - dt.timedelta(hours=1), False) == dt.timedelta(minutes=45)
    assert nl.next_live_interval(games, KICKOFF - dt.timedelta(minutes=15, seconds=10), False) == dt.timedelta(seconds=60)
    # after the game: wake up when "beendet" ends
    after = KICKOFF + dt.timedelta(hours=2)
    assert nl.next_live_interval(games, after, False, after + dt.timedelta(hours=2), done={1}) == dt.timedelta(hours=2)
    assert nl.next_live_interval([], after, False) == dt.timedelta(hours=6)


def test_live_attributes_from_schedule(u12_schedule):
    entry = nl.match_status_entry(u12_schedule, "2909589")
    players = nl.boxscore_players(_box([(PAUL_U12, "Paul", "Leinmüller", "15", 25)]), home=True)
    attrs = nl.live_attributes(entry, entry, U12_FID, players, PAUL_U12)
    assert attrs["heimspiel"] is True
    assert attrs["gegner"] == "TuS Fürstenfeldbruck 3"
    assert attrs["spielstand"] == "85:72"
    assert (attrs["punkte_heim"], attrs["punkte_gast"]) == (85, 72)
    assert attrs["periodenzahl"] == 8
    assert attrs["status_roh"] == "CLOSED"
    assert attrs["spieler_punkte"] == 25 and attrs["spieler_fouls"] is None
    assert len(attrs["viertel_ergebnisse"]) == 8


def test_live_attributes_away_game_from_status(u12_schedule):
    sched = nl.match_status_entry(u12_schedule, "2909634")  # away at TuS Fürstenfeldbruck 3
    status = {
        "data": {
            "matchesBy": [
                {
                    "fid": "2909634",
                    "scores": {"total": {"homeScore": 10, "awayScore": 14}, "partials": []},
                    "timeStatus": {"status": "IN_PROGRESS", "period": 3, "time": 312},
                }
            ]
        }
    }
    attrs = nl.live_attributes(nl.match_status_entry(status, "2909634"), sched, U12_FID, None, PAUL_U12)
    assert attrs["heimspiel"] is False
    assert attrs["spielstand"] == "14:10"
    assert attrs["viertel"] == 3 and attrs["zeit"] == 312
    assert attrs["spieler_punkte"] is None


def test_boxscore_players_missing():
    assert nl.boxscore_players({"data": {"matchBy": {"boxscore": None}}}, True) is None
    assert nl.boxscore_players(None, True) is None
