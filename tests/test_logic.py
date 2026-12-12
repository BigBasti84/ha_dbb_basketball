"""Unit tests for logic.py on data recorded from basketball-bund.net (2026-12-12)."""

import datetime as dt

import pytest

from conftest import RECORDED, TZ, U10_LIGA, U10_TEAM, U12_LIGA, U12_TEAM, load, logic


def test_parse_result():
    assert logic.parse_result("70:49") == (70, 49)
    assert logic.parse_result(" 0 : 20 ") == (0, 20)
    assert logic.parse_result(None) is None
    assert logic.parse_result("") is None
    assert logic.parse_result("abc") is None


def test_normalize_bye_and_forfeit(u12_matches):
    byes = [m for m in u12_matches if m.is_bye]
    assert byes and all(not m.has_result for m in byes)
    forfeit = next(m for m in u12_matches if m.result == "0:20" and m.home == "Slama Jama Gröbenzell 2")
    assert forfeit.forfeit
    assert forfeit.kickoff == dt.time(10, 45)


def test_midnight_kickoff_means_unknown_time(u12_matches):
    bye = next(m for m in u12_matches if m.matchday == 1 and m.is_bye)
    assert bye.kickoff is None


def test_matches_sorted_by_date(u10_matches):
    days = [m.day for m in u10_matches if m.day]
    assert days == sorted(days)


def test_pick_league_from_team_matches():
    for team, liga in ((U12_TEAM, U12_LIGA), (U10_TEAM, U10_LIGA)):
        league = logic.pick_league(load(f"team_{team}")["matches"])
        assert league["ligaId"] == liga
        assert league["seasonId"] == 2026


def test_pick_league_prefers_newest_season():
    old = {"ligaData": {"ligaId": 1, "seasonId": 2025}}
    new = {"ligaData": {"ligaId": 2, "seasonId": 2026}}
    assert logic.pick_league([old, old, old, new])["ligaId"] == 2
    assert logic.pick_league([]) is None
    assert logic.pick_league(None) is None


def test_computed_u12_table_matches_official_table(u12_matches):
    """The rules reproduce DBB's official table row by row."""
    official = logic.official_table(load(f"table_{U12_LIGA}")["tabelle"])
    computed = logic.compute_table(u12_matches)
    keys = ("platz", "team", "spiele", "siege", "niederlagen", "punkte", "koerbe", "gegenkoerbe", "differenz")
    assert [{k: r[k] for k in keys} for r in computed] == [{k: r[k] for k in keys} for r in official]


def test_official_u12_table_values():
    rows = logic.official_table(load(f"table_{U12_LIGA}")["tabelle"])
    own = next(r for r in rows if r["team"] == "Slama Jama Gröbenzell 2")
    assert (own["platz"], own["spiele"], own["siege"], own["niederlagen"], own["punkte"]) == (5, 6, 3, 2, 6)
    assert own["unentschieden"] == 1
    assert rows[-1]["punkte"] == -1  # ESV München 2: forfeit penalty


def test_u10_has_no_official_table():
    assert logic.official_table(load(f"table_{U10_LIGA}")["tabelle"]) is None


def test_computed_u10_table(u10_matches):
    rows = logic.compute_table(u10_matches)
    assert [r["team"] for r in rows] == [
        "SV Germering",
        "SV Mammendorf",
        "TuS Fürstenfeldbruck",
        "Slama Jama Gröbenzell",
        "ESV München",
        "SC Vierkirchen",
        "Gautinger Sportclub e.V.",
    ]
    own = rows[3]
    assert (own["spiele"], own["siege"], own["niederlagen"], own["punkte"], own["differenz"]) == (6, 3, 3, 5, 65)


def test_table_tie_break_by_basket_difference():
    def m(mid, h, g, score):
        hs, gs = score
        return logic.Match(mid, 1, dt.date(2026, 1, 1), None, h, g, 1, 2, hs, gs, True, False, False)

    rows = logic.compute_table([m(1, "A", "B", (50, 60)), m(2, "C", "A", (10, 80)), m(3, "B", "C", (40, 30))])
    # A: 2 pts, +60; B: 4 pts; C: 0 pts
    assert [r["team"] for r in rows] == ["B", "A", "C"]


def test_last_and_next_game_u12(u12_matches):
    last = logic.last_game(u12_matches, U12_TEAM, TZ)
    assert last["gegner"] == "SV Germering 2"
    assert last["heimspiel"] is False
    assert last["ergebnis"] == "86:14"  # own score first
    assert last["ergebnis_heim_gast"] == "14:86"
    assert last["ausgang"] == "sieg"

    nxt = logic.next_game(u12_matches, U12_TEAM, RECORDED)
    assert nxt["gegner"] == "TuS Fürstenfeldbruck 3"
    assert nxt["heimspiel"] is True
    assert nxt["anpfiff"] == "2026-12-13T09:00:00+01:00"
    assert nxt["ergebnis"] is None


def test_next_game_skips_byes(u10_matches):
    # U10 is spielfrei on 2026-12-12; the next real game is on 2027-01-31.
    nxt = logic.next_game(u10_matches, U10_TEAM, RECORDED)
    assert nxt["datum"] == "2027-01-31"
    assert nxt["gegner"] == "SV Mammendorf"


def test_matchday_dates_use_most_common_date(u10_matches):
    dates = logic.matchday_dates(u10_matches)
    # One game of matchday 11 was played early (2026-10-04); the matchday itself is later.
    assert dates[11] > dt.date(2026, 10, 4)


def test_matchday_overview_u12(u12_matches):
    # Saturday evening: matchday 9 is running (2 results, Gröbenzell plays Sunday),
    # same as DBB's actualMatchDay.
    ov = logic.matchday_overview(u12_matches, RECORDED.date())
    assert ov["spieltag"] == load(f"table_{U12_LIGA}")["ligaData"]["actualMatchDay"]["spieltag"] == 9
    assert ov["datum"] == "2026-12-12"
    assert [g["ergebnis"] for g in ov["spiele"]] == ["67:75", "140:51", None]
    assert ov["spielfrei"] == ["ESV München 2"]
    assert ov["vorheriger_spieltag"] == 8
    assert len(ov["vorherige_spiele"]) == 4 and all(g["ergebnis"] for g in ov["vorherige_spiele"])
    assert ov["naechster_spieltag"] == 10
    assert ov["naechster_spieltag_datum"] == "2027-01-16"

    # The Wednesday before: matchday 8 is current, 9 comes next.
    ov = logic.matchday_overview(u12_matches, dt.date(2026, 12, 9))
    assert (ov["spieltag"], ov["naechster_spieltag"]) == (8, 9)


def test_next_interval():
    sat = RECORDED  # Saturday
    mon = dt.datetime(2026, 12, 14, 12, 0, tzinfo=TZ)
    pending = logic.Match(1, 1, dt.date(2026, 12, 14), dt.time(10, 0), "A", "B", 1, 2, None, None, False, False, False)
    done = logic.Match(2, 1, dt.date(2026, 12, 14), dt.time(10, 0), "A", "B", 1, 2, 50, 40, False, False, False)
    assert logic.next_interval([], sat) == logic.INTERVAL_WEEKEND
    assert logic.next_interval([], mon) == logic.INTERVAL_DEFAULT
    assert logic.next_interval([done], mon) == logic.INTERVAL_DEFAULT
    assert logic.next_interval([pending], mon) == logic.INTERVAL_RESULTS_PENDING
    # Not started yet: no hourly polling.
    assert logic.next_interval([pending], mon.replace(hour=9)) == logic.INTERVAL_DEFAULT


@pytest.mark.parametrize("liga,team,official", [(U12_LIGA, U12_TEAM, True), (U10_LIGA, U10_TEAM, False)])
def test_build_state(liga, team, official):
    table = load(f"table_{liga}")
    state = logic.build_state(team, table["ligaData"], load(f"spielplan_{liga}")["matches"], table["tabelle"], RECORDED)
    assert state["tabelle_offiziell"] is official
    assert state["eigene_zeile"]["team"] == state["team"]
    assert state["liga_id"] == liga
    assert state["letztes_spiel"] and state["naechstes_spiel"]
    assert state["interval"] == logic.INTERVAL_WEEKEND
