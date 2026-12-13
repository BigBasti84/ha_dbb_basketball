"""Unit tests for logic.py on data recorded from basketball-bund.net (2026-12-12)."""

import datetime as dt

import pytest

from conftest import FIXTURES, RECORDED, TZ, U10_LIGA, U10_TEAM, U12_LIGA, U12_TEAM, load, logic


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


# --------------------------------------------------------------------------- player statistics

PAUL = 1090674
U12_TEAM_NAME = "Slama Jama Gröbenzell 2"
# Box scores recorded 2026-12-13 00:00 (matchdays 2, 3, 4, 5, 7, 8) and the
# next game (matchday 9, not played yet: no box score).
BOX_IDS = (2909554, 2909560, 2909564, 2909572, 2909580, 2909584)
NO_BOX_ID = 2909589


def _u12_stats(u12_matches, person_id=PAUL, skip=()):
    games = []
    for m in logic.boxscore_games(u12_matches, U12_TEAM):
        if m.match_id in skip:
            continue
        lines = logic.team_player_lines(load(f"boxscore_{m.match_id}"), U12_TEAM)
        if lines is not None:
            games.append((m, lines))
    return logic.aggregate_player_stats(games, U12_TEAM, person_id)


def _scorers():
    raw = (FIXTURES / f"statistik_{U12_LIGA}.html").read_bytes()
    return logic.parse_league_scorers(logic.decode_page(raw, "UTF-8"))


def test_league_has_statistics():
    assert logic.league_has_statistics(load(f"table_{U12_LIGA}")["ligaData"])
    assert not logic.league_has_statistics(load(f"table_{U10_LIGA}")["ligaData"])
    assert not logic.league_has_statistics(None)


def test_boxscore_games_are_played_games(u12_matches):
    assert [m.match_id for m in logic.boxscore_games(u12_matches, U12_TEAM)] == list(BOX_IDS)


def test_missing_boxscore_is_none():
    assert logic.team_player_lines(load(f"boxscore_{NO_BOX_ID}"), U12_TEAM) is None
    assert logic.team_player_lines({}, U12_TEAM) is None
    # team not in the game
    assert logic.team_player_lines(load(f"boxscore_{BOX_IDS[0]}"), 1) is None


def test_aggregation_matches_league_page(u12_matches):
    """Summed box scores give the statistics page's points/games per named player."""
    stats = _u12_stats(u12_matches)
    assert stats["spiele_mit_statistik"] == 6
    assert stats["stand"] == "2026-12-06"
    assert len(stats["spieler"]) == 11
    mine = {r["name"]: (r["punkte"], r["spiele"]) for r in stats["spieler"] if r["platz"]}
    page = {
        f"{r['vorname']} {r['nachname']}": (r["punkte"], r["spiele"])
        for r in _scorers()["rows"]
        if r["team"] == U12_TEAM_NAME and "*" not in r["nachname"]
    }
    assert mine == page
    assert mine["Lukas Stawinski"] == (57, 5)
    points = [r["punkte"] for r in stats["spieler"] if r["platz"]]
    assert points == sorted(points, reverse=True)


def test_anonymous_players_one_row_last(u12_matches):
    stats = _u12_stats(u12_matches)
    anon = stats["spieler"][-1]
    assert anon["name"] == "Anonyme Spieler"
    assert anon["platz"] is None and anon["person_id"] is None and anon["nummer"] is None
    assert anon["punkte"] == 39
    assert not anon["ist_spieler"]
    assert [r["name"] for r in stats["spieler"]].count("Anonyme Spieler") == 1
    assert all("*" not in r["name"] for r in stats["spieler"])


def test_configured_player(u12_matches):
    stats = _u12_stats(u12_matches)
    paul = [r for r in stats["spieler"] if r["ist_spieler"]]
    assert len(paul) == 1
    info = logic.player_summary(stats, PAUL, _scorers(), U12_TEAM_NAME)
    assert info["schnitt"] == 10.0
    assert info["name"] == "Paul Leinmüller"
    assert info["player_id"] == 4529452
    assert (info["punkte"], info["spiele"], info["dreier"], info["freiwuerfe"], info["fouls"]) == (40, 4, 5, "1/2", 1)
    assert info["team_rang"] == 3
    assert info["liga_rang"] == 13
    assert info["liga_anzahl_spieler"] == 95
    assert info["letztes_spiel_datum"] == "2026-12-06"
    assert info["letztes_spiel_punkte"] == 17


def test_configured_player_without_league_page(u12_matches):
    info = logic.player_summary(_u12_stats(u12_matches), PAUL, None, U12_TEAM_NAME)
    assert info["schnitt"] == 10.0
    assert info["liga_rang"] is None and info["liga_anzahl_spieler"] is None


def test_player_not_found(u12_matches):
    stats = _u12_stats(u12_matches, person_id=1)
    assert not any(r["ist_spieler"] for r in stats["spieler"])
    info = logic.player_summary(stats, 1, _scorers(), U12_TEAM_NAME)
    assert info["schnitt"] is None
    assert info["hinweis"] == "Spieler nicht gefunden"


def test_missing_boxscore_is_skipped(u12_matches):
    """A game without a box score is left out; the rest still counts."""
    stats = _u12_stats(u12_matches, skip={2909584})
    assert stats["spiele_mit_statistik"] == 5
    assert stats["stand"] == "2026-11-29"
    info = logic.player_summary(stats, PAUL, None, U12_TEAM_NAME)
    assert (info["punkte"], info["spiele"]) == (23, 3)


def test_last_game_points_none_when_not_playing(u12_matches):
    stats = _u12_stats(u12_matches, person_id=1105973)  # Paul Leberle: 3 of 6 games
    played_last = any(
        line["person_id"] == 1105973
        for line in logic.team_player_lines(load("boxscore_2909584"), U12_TEAM)
    )
    assert (stats["letztes_spiel_punkte"] is None) is (not played_last)


def test_jersey_number_ignores_placeholder_zero(u12_matches):
    """Box scores often carry "0"; the real numbers win (tie: most recent game)."""
    stats = _u12_stats(u12_matches)
    numbers = {r["name"]: r["nummer"] for r in stats["spieler"]}
    assert numbers == {
        "Paul Leinmüller": "15",
        "Lukas Stawinski": "12",  # 14 and 12 once each: tie, newest game wins
        "Benedikt Kleber": "14",
        "Anastasiia Pianykh": "5",  # 12 and 5: tie, newest wins
        "Dragos Mihail Bilibau": "4",  # 4 twice
        "Paul Leberle": "9",
        "Emmanuel Terán-Tambaco": "7",
        "Leon Truxa": "15",
        "Oskar Berger": "13",
        "Tobias Keller": "6",
        "Anonyme Spieler": None,
    }
    assert logic.player_summary(stats, PAUL, None, U12_TEAM_NAME)["nummer"] == "15"


def test_jersey_number_only_zero_and_ties():
    pick = logic.pick_jersey_number
    assert pick(["0", "0"]) == "0"  # never another number
    assert pick([None, None]) is None
    assert pick([]) is None
    assert pick(["0", "7", "0"]) == "7"
    assert pick(["12", "5"]) == "5"  # tie: most recent game
    assert pick(["5", "12"]) == "12"
    assert pick(["12", "12", "5", "0"]) == "12"  # most frequent beats most recent
    assert pick(["12", "5", "12", "5", "0"]) == "5"  # tie again: newest non-zero
    assert pick(["8", None, "0"]) == "8"


def test_jersey_number_only_zero_in_box_scores(u12_matches):
    """Leaving out the games with real numbers leaves "0" (no other number known)."""
    stats = _u12_stats(u12_matches, skip={2909564, 2909580})
    numbers = {r["name"]: r["nummer"] for r in stats["spieler"] if r["platz"]}
    assert set(numbers.values()) == {"0"}


def test_parse_league_scorers_latin1_and_anonymous_rows():
    page = _scorers()
    assert page["stand"] == "2026-12-12"
    assert len(page["rows"]) == 95
    assert page["rows"][0]["rang"] == 1
    assert any(r["nachname"] == "****" for r in page["rows"])
    assert logic.league_rank(page, "****", "***", "TSV Olching")[0] == 2  # matching works on text only
    # Same page delivered as latin-1 (DBB's former encoding)
    text = (FIXTURES / f"statistik_{U12_LIGA}.html").read_text(encoding="utf-8")
    latin = logic.decode_page(text.replace("UTF-8", "ISO-8859-1").encode("latin-1"), "ISO-8859-1")
    rank, count = logic.league_rank(logic.parse_league_scorers(latin), "Leinmüller", "Paul", U12_TEAM_NAME)
    assert (rank, count) == (13, 95)
    # No charset declared and invalid UTF-8: falls back to latin-1
    assert "Leinmüller" in logic.decode_page("Leinmüller".encode("latin-1"), None)
    assert logic.parse_league_scorers("<html></html>") == {"rows": [], "stand": None}


# --------------------------------------------------------------------------- v0.3.0: pending box scores
# Fixtures *_2026-12-13 recorded 2026-12-13 13:30: today's game (2909589,
# 85:72, not confirmed) has an empty box score template; matchday 7 (2909580)
# changed from 57:58 to a 0:20 forfeit.

NOW13 = dt.datetime(2026, 12, 13, 13, 30, tzinfo=TZ)
TODAY_ID = 2909589


def _matches13():
    return logic.normalize_matches(load(f"spielplan_{U12_LIGA}_2026-12-13")["matches"])


def _box13(match_id):
    """Newest recorded box score of a game (2026-12-13 recording where there is one)."""
    dated = FIXTURES / f"boxscore_{match_id}_2026-12-13.json"
    return load(dated.stem if dated.exists() else f"boxscore_{match_id}")


def _entries13(matches, override=None):
    override = override or {}
    out = []
    for m in logic.boxscore_games(matches, U12_TEAM):
        data = override.get(m.match_id) or _box13(m.match_id)
        out.append((m, logic.team_player_lines(data, U12_TEAM)))
    return out


def _scorers13():
    raw = (FIXTURES / f"statistik_{U12_LIGA}_2026-12-13.html").read_bytes()
    return logic.parse_league_scorers(logic.decode_page(raw, None))


def _filled_today():
    """Today's box score filled in: Paul 25 points, the rest 60, sum = 85."""
    import copy

    data = copy.deepcopy(_box13(TODAY_ID))
    rows = data["matchBoxscore"]["homePlayerStats"]
    rest = 60
    for row in rows:
        if row["player"]["person"]["id"] == PAUL:
            row["pts"] = 25.0
        elif rest:
            row["pts"], rest = float(min(rest, 20)), rest - min(rest, 20)
    return data


def _by_id(matches, match_id):
    return next(m for m in matches if m.match_id == match_id)


def test_boxscore_complete_rules():
    matches = _matches13()
    today = _by_id(matches, TODAY_ID)
    lines = logic.team_player_lines(_box13(TODAY_ID), U12_TEAM)
    assert not logic.boxscore_complete(today, lines, U12_TEAM)  # 0 of 85
    assert logic.boxscore_pending(today, lines, U12_TEAM, NOW13)
    assert logic.boxscore_complete(today, logic.team_player_lines(_filled_today(), U12_TEAM), U12_TEAM)
    # forfeits are complete as they are (roster with 0 points)
    md2, md7 = _by_id(matches, 2909554), _by_id(matches, 2909580)
    assert md2.forfeit and logic.boxscore_complete(md2, logic.team_player_lines(_box13(2909554), U12_TEAM), U12_TEAM)
    assert md7.forfeit and logic.boxscore_complete(md7, logic.team_player_lines(_box13(2909580), U12_TEAM), U12_TEAM)
    # matchday 4: never filled (0 of 40), older than 14 days -> counted as it is
    md4 = _by_id(matches, 2909564)
    md4_lines = logic.team_player_lines(_box13(2909564), U12_TEAM)
    assert not logic.boxscore_complete(md4, md4_lines, U12_TEAM)
    assert not logic.boxscore_pending(md4, md4_lines, U12_TEAM, NOW13)
    # no box score yet: pending for 14 days, then skipped; forfeits never pending
    assert logic.boxscore_pending(today, None, U12_TEAM, NOW13)
    assert not logic.boxscore_pending(today, None, U12_TEAM, NOW13 + dt.timedelta(days=15))
    assert not logic.boxscore_pending(md7, None, U12_TEAM, NOW13)


def test_empty_template_of_today_is_pending():
    """Paul = 40 / 4 / 10.0 as on the DBB page; today's game listed as pending."""
    stats = logic.build_statistics(_entries13(_matches13()), U12_TEAM, PAUL, NOW13)
    assert stats["spiele_mit_statistik"] == 6
    assert stats["stand"] == "2026-12-06"
    assert stats["ausstehend"] == 1
    assert stats["ausstehend_spiele"] == [
        {"datum": "2026-12-13", "gegner": "TuS Fürstenfeldbruck 3", "ergebnis": "85:72"}
    ]
    info = logic.player_summary(stats, PAUL, _scorers13(), U12_TEAM_NAME)
    assert (info["schnitt"], info["punkte"], info["spiele"]) == (10.0, 40, 4)
    assert info["letztes_spiel_status"] == "ausstehend"
    assert info["letztes_spiel_punkte"] == 17 and info["letztes_spiel_datum"] == "2026-12-06"
    assert info["statistik_ausstehend"] == stats["ausstehend_spiele"]
    assert (info["dbb_punkte"], info["dbb_spiele"], info["dbb_schnitt"], info["dbb_stand"]) == (
        40, 4, 10.0, "2026-12-13"
    )
    assert info["liga_rang"] == 13
    # matchday 4 (empty, old) and matchday 2 (forfeit) count with 0 points
    page = {
        f"{r['vorname']} {r['nachname']}": (r["punkte"], r["spiele"])
        for r in _scorers13()["rows"]
        if r["team"] == U12_TEAM_NAME and "*" not in r["nachname"]
    }
    mine = {r["name"]: (r["punkte"], r["spiele"]) for r in stats["spieler"] if r["platz"]}
    assert mine == page


def test_filled_box_score_of_today_counts():
    entries = _entries13(_matches13(), {TODAY_ID: _filled_today()})
    stats = logic.build_statistics(entries, U12_TEAM, PAUL, NOW13)
    assert stats["ausstehend"] == 0 and stats["ausstehend_spiele"] == []
    assert stats["spiele_mit_statistik"] == 7
    assert stats["stand"] == "2026-12-13"
    info = logic.player_summary(stats, PAUL, None, U12_TEAM_NAME)
    assert (info["punkte"], info["spiele"], info["schnitt"]) == (65, 5, 13.0)
    assert info["letztes_spiel_status"] == "erfasst"
    assert info["letztes_spiel_punkte"] == 25
    assert info["dbb_punkte"] is None and info["dbb_stand"] is None


def test_pending_game_older_than_14_days_counts_with_zero():
    later = NOW13 + dt.timedelta(days=14, hours=1)
    stats = logic.build_statistics(_entries13(_matches13()), U12_TEAM, PAUL, later)
    assert stats["ausstehend"] == 0
    info = logic.player_summary(stats, PAUL, None, U12_TEAM_NAME)
    assert (info["punkte"], info["spiele"], info["schnitt"]) == (40, 5, 8.0)
    assert info["letztes_spiel_status"] == "erfasst"
    assert info["letztes_spiel_punkte"] == 0


def test_status_not_played():
    stats = logic.build_statistics(
        _entries13(_matches13(), {TODAY_ID: _filled_today()}), U12_TEAM, 1105973, NOW13
    )  # Paul Leberle is not in today's box score
    played = any(
        line["person_id"] == 1105973 for line in logic.team_player_lines(_filled_today(), U12_TEAM)
    )
    assert stats["letztes_spiel_status"] == ("erfasst" if played else "nicht gespielt")
    assert logic.build_statistics([], U12_TEAM, PAUL, NOW13)["letztes_spiel_status"] is None
    assert logic.build_statistics(_entries13(_matches13()), U12_TEAM, None, NOW13)["letztes_spiel_status"] is None


def test_cache_refetch_rules(u12_matches):
    old_md7 = _by_id(u12_matches, 2909580)  # 57:58 when v0.2.0 fetched it
    new_md7 = _by_id(_matches13(), 2909580)  # now 0:20 forfeit
    assert (old_md7.result, new_md7.result) == ("57:58", "0:20")
    old_lines = logic.team_player_lines(load("boxscore_2909580"), U12_TEAM)
    cached = (old_md7.result, old_md7.confirmed, old_lines)
    assert logic.boxscore_needs_fetch(new_md7, cached, U12_TEAM)  # result changed
    # complete and unchanged: skipped
    new_lines = logic.team_player_lines(_box13(2909580), U12_TEAM)
    assert not logic.boxscore_needs_fetch(new_md7, (new_md7.result, new_md7.confirmed, new_lines), U12_TEAM)
    md8 = _by_id(_matches13(), 2909584)
    md8_lines = logic.team_player_lines(_box13(2909584), U12_TEAM)
    assert not logic.boxscore_needs_fetch(md8, (md8.result, md8.confirmed, md8_lines), U12_TEAM)
    assert logic.boxscore_needs_fetch(md8, (md8.result, not md8.confirmed, md8_lines), U12_TEAM)
    # never fetched, pending (incomplete) or no box score: fetch
    today = _by_id(_matches13(), TODAY_ID)
    assert logic.boxscore_needs_fetch(today, None, U12_TEAM)
    today_lines = logic.team_player_lines(_box13(TODAY_ID), U12_TEAM)
    assert logic.boxscore_needs_fetch(today, (today.result, today.confirmed, today_lines), U12_TEAM)
    assert logic.boxscore_needs_fetch(today, (today.result, today.confirmed, None), U12_TEAM)


def test_results_signature_changes(u12_matches):
    assert logic.results_signature(u12_matches, U12_TEAM) != logic.results_signature(_matches13(), U12_TEAM)
    assert logic.results_signature(_matches13(), U12_TEAM) == logic.results_signature(_matches13(), U12_TEAM)


def test_stats_interval():
    matches = _matches13()
    today = _by_id(matches, TODAY_ID)
    assert logic.stats_interval([], NOW13) == dt.timedelta(hours=24)
    assert logic.stats_interval([today], NOW13) == dt.timedelta(hours=1)
    assert logic.stats_interval([today], NOW13 + dt.timedelta(hours=43)) == dt.timedelta(hours=1)  # kickoff 09:00, 47 h later
    assert logic.stats_interval([today], NOW13 + dt.timedelta(hours=45)) == dt.timedelta(hours=3)
    assert logic.stats_interval([today], NOW13 + dt.timedelta(days=10)) == dt.timedelta(hours=3)
    pending = logic.pending_games(_entries13(matches), U12_TEAM, NOW13)
    assert [m.match_id for m in pending] == [TODAY_ID]
    assert logic.pending_games(_entries13(matches), U12_TEAM, NOW13 + dt.timedelta(days=15)) == []
