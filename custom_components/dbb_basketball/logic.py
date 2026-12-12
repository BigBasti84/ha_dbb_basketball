"""Pure, Home-Assistant-free logic for DBB league data.

Everything here works on the JSON returned by the basketball-bund.net REST API
(already decoded) and is unit tested in ``tests/test_logic.py``.

Scoring rules (verified 2026-12-12 against the official U12 table, liga 53840):
win 2, draw 1, loss 0, forfeit loss (0:20) -1. Results count as soon as they
are entered, also before they are confirmed. Equal points are ordered by the
basket difference over all games (not head-to-head), then by baskets scored.
"""

from __future__ import annotations

import html
import re
from collections import Counter
from dataclasses import dataclass
from datetime import date, datetime, time, timedelta, tzinfo
from typing import Any

POINTS_WIN = 2
POINTS_DRAW = 1
POINTS_LOSS = 0
POINTS_FORFEIT_LOSS = -1
FORFEIT_SCORE = 20

INTERVAL_DEFAULT = timedelta(hours=6)
INTERVAL_WEEKEND = timedelta(hours=2)
INTERVAL_RESULTS_PENDING = timedelta(hours=1)
RESULTS_PENDING_WINDOW = timedelta(hours=48)


@dataclass(frozen=True)
class Match:
    """One game of a league, normalised."""

    match_id: int
    matchday: int
    day: date | None
    kickoff: time | None  # None when DBB gives no time ("00:00")
    home: str | None  # None = bye (spielfrei)
    guest: str | None
    home_id: int | None  # teamPermanentId
    guest_id: int | None
    home_score: int | None
    guest_score: int | None
    confirmed: bool
    cancelled: bool
    forfeit: bool

    @property
    def is_bye(self) -> bool:
        return self.home is None or self.guest is None

    @property
    def has_result(self) -> bool:
        return self.home_score is not None and self.guest_score is not None

    @property
    def result(self) -> str | None:
        if not self.has_result:
            return None
        return f"{self.home_score}:{self.guest_score}"

    def as_dict(self) -> dict[str, Any]:
        """Compact form for sensor attributes (German keys, the UI is German)."""
        return {
            "spieltag": self.matchday,
            "datum": self.day.isoformat() if self.day else None,
            "uhrzeit": self.kickoff.strftime("%H:%M") if self.kickoff else None,
            "heim": self.home,
            "gast": self.guest,
            "ergebnis": self.result,
            "bestaetigt": self.confirmed,
            "abgesagt": self.cancelled,
            "kampflos": self.forfeit,
        }


def parse_result(value: str | None) -> tuple[int, int] | None:
    """Parse "70:49" into (70, 49); anything else gives None."""
    if not value or ":" not in value:
        return None
    left, _, right = value.partition(":")
    try:
        return int(left.strip()), int(right.strip())
    except ValueError:
        return None


def _parse_day(value: str | None) -> date | None:
    if not value:
        return None
    try:
        return date.fromisoformat(value)
    except ValueError:
        return None


def _parse_time(value: str | None) -> time | None:
    if not value or value == "00:00":
        return None
    try:
        return time.fromisoformat(value)
    except ValueError:
        return None


def normalize_match(raw: dict[str, Any]) -> Match:
    home = raw.get("homeTeam") or {}
    guest = raw.get("guestTeam") or {}
    score = parse_result(raw.get("result"))
    forfeit = bool(raw.get("verzicht")) or (
        score is not None and sorted(score) == [0, FORFEIT_SCORE]
    )
    return Match(
        match_id=int(raw.get("matchId") or 0),
        matchday=int(raw.get("matchDay") or 0),
        day=_parse_day(raw.get("kickoffDate")),
        kickoff=_parse_time(raw.get("kickoffTime")),
        home=home.get("teamname"),
        guest=guest.get("teamname"),
        home_id=home.get("teamPermanentId"),
        guest_id=guest.get("teamPermanentId"),
        home_score=score[0] if score else None,
        guest_score=score[1] if score else None,
        confirmed=bool(raw.get("ergebnisbestaetigt")),
        cancelled=bool(raw.get("abgesagt")),
        forfeit=forfeit,
    )


def normalize_matches(raw_matches: list[dict[str, Any]] | None) -> list[Match]:
    matches = [normalize_match(m) for m in raw_matches or []]
    return sorted(matches, key=lambda m: (m.day or date.max, m.kickoff or time.min, m.match_id))


# --------------------------------------------------------------------------- league


def pick_league(team_matches: list[dict[str, Any]] | None) -> dict[str, Any] | None:
    """Pick the team's league: newest season, then the league with most games."""
    leagues: dict[int, dict[str, Any]] = {}
    counts: Counter[int] = Counter()
    for raw in team_matches or []:
        liga = raw.get("ligaData") or {}
        liga_id = liga.get("ligaId")
        if not liga_id:
            continue
        leagues[liga_id] = liga
        counts[liga_id] += 1
    if not leagues:
        return None
    best = max(leagues, key=lambda lid: (leagues[lid].get("seasonId") or 0, counts[lid], lid))
    return leagues[best]


def team_name_in_league(matches: list[Match], team_id: int) -> str | None:
    for m in matches:
        if m.home_id == team_id:
            return m.home
        if m.guest_id == team_id:
            return m.guest
    return None


# --------------------------------------------------------------------------- table


def _row(rank: int, team: str, d: dict[str, int]) -> dict[str, Any]:
    return {
        "platz": rank,
        "team": team,
        "spiele": d["spiele"],
        "siege": d["siege"],
        "niederlagen": d["niederlagen"],
        "unentschieden": d["unentschieden"],
        "punkte": d["punkte"],
        "koerbe": d["koerbe"],
        "gegenkoerbe": d["gegenkoerbe"],
        "differenz": d["koerbe"] - d["gegenkoerbe"],
    }


def compute_table(matches: list[Match]) -> list[dict[str, Any]]:
    """League table from results (used where DBB publishes none, e.g. U10)."""
    stats: dict[str, dict[str, int]] = {}

    def entry(team: str) -> dict[str, int]:
        return stats.setdefault(
            team,
            dict(spiele=0, siege=0, niederlagen=0, unentschieden=0, punkte=0, koerbe=0, gegenkoerbe=0),
        )

    for m in matches:
        if m.is_bye:
            continue
        # Teams without a result yet still appear in the table.
        entry(m.home)  # type: ignore[arg-type]
        entry(m.guest)  # type: ignore[arg-type]
        if not m.has_result or m.cancelled:
            continue
        for me, own, opp in ((m.home, m.home_score, m.guest_score), (m.guest, m.guest_score, m.home_score)):
            d = entry(me)  # type: ignore[arg-type]
            d["spiele"] += 1
            d["koerbe"] += own  # type: ignore[operator]
            d["gegenkoerbe"] += opp  # type: ignore[operator]
            if own > opp:  # type: ignore[operator]
                d["siege"] += 1
                d["punkte"] += POINTS_WIN
            elif own < opp:  # type: ignore[operator]
                d["niederlagen"] += 1
                d["punkte"] += POINTS_FORFEIT_LOSS if (own, opp) == (0, FORFEIT_SCORE) else POINTS_LOSS
            else:
                d["unentschieden"] += 1
                d["punkte"] += POINTS_DRAW

    order = sorted(
        stats,
        key=lambda t: (
            -stats[t]["punkte"],
            -(stats[t]["koerbe"] - stats[t]["gegenkoerbe"]),
            -stats[t]["koerbe"],
            t,
        ),
    )
    return [_row(i, team, stats[team]) for i, team in enumerate(order, 1)]


def official_table(tabelle: dict[str, Any] | None) -> list[dict[str, Any]] | None:
    """Convert DBB's ``data.tabelle`` into the same row format; None if absent."""
    entries = (tabelle or {}).get("entries") or []
    if not entries:
        return None
    rows = []
    for e in entries:
        team = (e.get("team") or {}).get("teamname")
        spiele = int(e.get("anzspiele") or 0)
        siege = int(e.get("s") or 0)
        niederlagen = int(e.get("n") or 0)
        rows.append(
            {
                "platz": int(e.get("rang") or 0),
                "team": team,
                "spiele": spiele,
                "siege": siege,
                "niederlagen": niederlagen,
                "unentschieden": max(spiele - siege - niederlagen, 0),
                "punkte": int(e.get("anzGewinnpunkte") or 0),
                "koerbe": int(e.get("koerbe") or 0),
                "gegenkoerbe": int(e.get("gegenKoerbe") or 0),
                "differenz": int(e.get("korbdiff") or 0),
            }
        )
    return sorted(rows, key=lambda r: r["platz"])


# --------------------------------------------------------------------------- team view


def _kickoff_dt(m: Match, tz: tzinfo) -> datetime | None:
    if m.day is None:
        return None
    return datetime.combine(m.day, m.kickoff or time(0, 0), tzinfo=tz)


def team_games(matches: list[Match], team_id: int) -> list[Match]:
    return [m for m in matches if not m.is_bye and team_id in (m.home_id, m.guest_id)]


def game_from_team_view(m: Match, team_id: int, tz: tzinfo) -> dict[str, Any]:
    home = m.home_id == team_id
    own = m.home_score if home else m.guest_score
    opp = m.guest_score if home else m.home_score
    outcome = None
    if own is not None and opp is not None:
        outcome = "sieg" if own > opp else "niederlage" if own < opp else "unentschieden"
    kickoff = _kickoff_dt(m, tz)
    return {
        "gegner": m.guest if home else m.home,
        "heimspiel": home,
        "spieltag": m.matchday,
        "datum": m.day.isoformat() if m.day else None,
        "uhrzeit": m.kickoff.strftime("%H:%M") if m.kickoff else None,
        "anpfiff": kickoff.isoformat() if kickoff else None,
        "eigene_punkte": own,
        "gegner_punkte": opp,
        "ergebnis": f"{own}:{opp}" if outcome else None,
        "ergebnis_heim_gast": m.result,
        "ausgang": outcome,
        "bestaetigt": m.confirmed,
        "abgesagt": m.cancelled,
        "kampflos": m.forfeit,
    }


def last_game(matches: list[Match], team_id: int, tz: tzinfo) -> dict[str, Any] | None:
    played = [m for m in team_games(matches, team_id) if m.has_result and not m.cancelled]
    if not played:
        return None
    return game_from_team_view(played[-1], team_id, tz)


def next_game(matches: list[Match], team_id: int, now: datetime) -> dict[str, Any] | None:
    tz = now.tzinfo
    assert tz is not None
    for m in team_games(matches, team_id):
        if m.has_result or m.cancelled or m.day is None:
            continue
        if m.day < now.date():
            continue  # past game still without result: not "next"
        return game_from_team_view(m, team_id, tz)
    return None


# --------------------------------------------------------------------------- matchdays


def matchday_dates(matches: list[Match]) -> dict[int, date]:
    """Date of each matchday: the most common date of its games (earliest on a tie).

    DBB matchday numbers are not chronological and single games get moved, so
    neither the number nor the earliest game date works for ordering.
    """
    by_day: dict[int, Counter[date]] = {}
    for m in matches:
        if m.is_bye or m.day is None:
            continue
        by_day.setdefault(m.matchday, Counter())[m.day] += 1
    result = {}
    for md, counter in by_day.items():
        top = max(counter.values())
        result[md] = min(d for d, n in counter.items() if n == top)
    return result


def matchday_overview(matches: list[Match], today: date) -> dict[str, Any]:
    """Current matchday (latest one dated today or earlier), the one before and the next one.

    A matchday stays current over its whole weekend, so it can hold results
    and games still to play at the same time.
    """
    dates = matchday_dates(matches)
    ordered = sorted(dates, key=lambda md: (dates[md], md))
    current = None
    upcoming = None
    for md in ordered:
        if dates[md] <= today:
            current = md
        elif upcoming is None:
            upcoming = md
    if current is None and ordered:
        current, upcoming = ordered[0], (ordered[1] if len(ordered) > 1 else None)
    previous = None
    if current is not None:
        idx = ordered.index(current)
        previous = ordered[idx - 1] if idx > 0 else None

    def games(md: int | None) -> list[dict[str, Any]]:
        if md is None:
            return []
        return [m.as_dict() for m in matches if m.matchday == md and not m.is_bye]

    def byes(md: int | None) -> list[str]:
        if md is None:
            return []
        return [m.home or m.guest for m in matches if m.matchday == md and m.is_bye and (m.home or m.guest)]  # type: ignore[misc]

    return {
        "spieltag": current,
        "datum": dates[current].isoformat() if current is not None else None,
        "spiele": games(current),
        "spielfrei": byes(current),
        "vorheriger_spieltag": previous,
        "vorheriger_spieltag_datum": dates[previous].isoformat() if previous is not None else None,
        "vorherige_spiele": games(previous),
        "naechster_spieltag": upcoming,
        "naechster_spieltag_datum": dates[upcoming].isoformat() if upcoming is not None else None,
        "naechste_spiele": games(upcoming),
        "naechste_spielfrei": byes(upcoming),
        "anzahl_spieltage": len(ordered),
    }


# --------------------------------------------------------------------------- polling


def next_interval(matches: list[Match], now: datetime) -> timedelta:
    """Poll more often while results are expected.

    - Any league game started in the last 48 h without a result: hourly.
    - Saturday/Sunday: every 2 h.
    - Otherwise every 6 h.
    """
    tz = now.tzinfo
    assert tz is not None
    for m in matches:
        if m.is_bye or m.has_result or m.cancelled:
            continue
        kickoff = _kickoff_dt(m, tz)
        if kickoff is None:
            continue
        if now - RESULTS_PENDING_WINDOW <= kickoff <= now:
            return INTERVAL_RESULTS_PENDING
    if now.weekday() >= 5:
        return INTERVAL_WEEKEND
    return INTERVAL_DEFAULT


# --------------------------------------------------------------------------- state


def build_state(
    team_id: int,
    league: dict[str, Any],
    raw_matches: list[dict[str, Any]] | None,
    raw_table: dict[str, Any] | None,
    now: datetime,
) -> dict[str, Any]:
    """Everything the sensors need, from one league fetch."""
    tz = now.tzinfo
    assert tz is not None
    matches = normalize_matches(raw_matches)
    table = official_table(raw_table)
    official = table is not None
    if table is None:
        table = compute_table(matches)
    name = team_name_in_league(matches, team_id)
    own_row = next((r for r in table if r["team"] == name), None)
    return {
        "team": name,
        "liga_id": league.get("ligaId"),
        "liga": league.get("liganame"),
        "saison": league.get("seasonName"),
        "altersklasse": league.get("akName"),
        "tabelle_offiziell": official,
        "tabelle": table,
        "eigene_zeile": own_row,
        "letztes_spiel": last_game(matches, team_id, tz),
        "naechstes_spiel": next_game(matches, team_id, now),
        "spieltag": matchday_overview(matches, now.date()),
        "interval": next_interval(matches, now),
    }


# --------------------------------------------------------------------------- player statistics
#
# Source: the public box scores (``/rest/match/id/{matchId}/boxscore``) of the
# team's games. Verified 2026-12-12: summing them per player gives exactly the
# points/games of the DBB statistics page (statBesteWerfer) for league 53840.
# Players without publication consent come as anonymous entries (playerId 0,
# person id 0, names "***"); they are never identified, only summed up in one
# row "Anonyme Spieler".

ANONYMOUS_NAME = "Anonyme Spieler"
STATS_SOURCE = "basketball-bund.net Boxscores"
PLAYER_NOT_FOUND = "Spieler nicht gefunden"


def league_has_statistics(league: dict[str, Any] | None) -> bool:
    """True when DBB keeps player statistics for the league (``statisticType`` ≠ 0)."""
    try:
        return int((league or {}).get("statisticType") or 0) != 0
    except (TypeError, ValueError):
        return False


def boxscore_games(matches: list[Match], team_id: int) -> list[Match]:
    """The team's games that can have a box score (result entered, not cancelled)."""
    return [m for m in team_games(matches, team_id) if m.has_result and not m.cancelled]


def _num(value: Any) -> int:
    try:
        return int(round(float(value or 0)))
    except (TypeError, ValueError):
        return 0


def _made(stats: dict[str, Any], key: str) -> int:
    return _num((stats.get(key) or {}).get("made"))


def team_player_lines(boxscore: dict[str, Any] | None, team_id: int) -> list[dict[str, Any]] | None:
    """The team's player lines of one box score (``data`` of the endpoint).

    None when the game has no box score or no player lines for the team
    (statistics not entered yet) or the team is not part of the game.
    """
    data = boxscore or {}
    box = data.get("matchBoxscore")
    if not box:
        return None
    if (data.get("homeTeam") or {}).get("teamPermanentId") == team_id:
        side = "homePlayerStats"
    elif (data.get("guestTeam") or {}).get("teamPermanentId") == team_id:
        side = "guestPlayerStats"
    else:
        return None
    lines = []
    for raw in box.get(side) or []:
        player = raw.get("player") or {}
        person = player.get("person") or {}
        person_id = _num(person.get("id"))
        anonymous = bool(player.get("anonym") or person.get("anonym")) or person_id == 0
        lines.append(
            {
                "anonym": anonymous,
                "person_id": None if anonymous else person_id,
                "player_id": None if anonymous else (_num(player.get("playerId")) or None),
                "name": ANONYMOUS_NAME
                if anonymous
                else " ".join(p for p in (person.get("vorname"), person.get("nachname")) if p),
                "nummer": None if anonymous else (str(player.get("no")).strip() if player.get("no") not in (None, "") else None),
                "punkte": _num(raw.get("pts")),
                "dreier": _made(raw, "threePoints"),
                "fw_made": _made(raw, "onePoints"),
                "fw_attempted": _num((raw.get("onePoints") or {}).get("attempted")),
                "fouls": _num(raw.get("fouls")),
                "vorname": None if anonymous else person.get("vorname"),
                "nachname": None if anonymous else person.get("nachname"),
            }
        )
    # An empty side (game not played or statistics not entered) counts as missing.
    return lines or None


def pick_jersey_number(numbers: list[str | None]) -> str | None:
    """The jersey number shown for a player.

    ``numbers``: the player's number per box score, oldest game first. Box
    scores often carry "0" as a placeholder, so "0" is ignored; the most
    frequent other number wins, on a tie the one seen in the most recent
    game. "0" only when the player never had another number; None when no
    box score had a number.
    """
    given = [n for n in numbers if n]
    real = [n for n in given if n != "0"]
    if not real:
        return "0" if given else None
    counts = Counter(real)
    best = max(counts.values())
    return next(n for n in reversed(real) if counts[n] == best)


def _schnitt(points: int, games: int) -> float | None:
    return round(points / games, 1) if games else None


def aggregate_player_stats(
    games: list[tuple[Match, list[dict[str, Any]]]],
    team_id: int,
    person_id: int | None = None,
) -> dict[str, Any]:
    """Sum the box score lines of the team's games.

    ``games``: (match, lines from ``team_player_lines``) for every game with a
    box score. "Games" of a player = number of box scores he appears in.
    Named players are sorted by points (then average, then name) and get a
    team rank (equal points share the rank); the "Anonyme Spieler" row is
    always last and has no rank.
    """
    ordered = sorted(games, key=lambda g: (g[0].day or date.min, g[0].kickoff or time.min, g[0].match_id))
    totals: dict[Any, dict[str, Any]] = {}
    for _match, lines in ordered:
        anon_in_game = False
        for line in lines:
            key = "anonym" if line["anonym"] else line["person_id"]
            row = totals.setdefault(
                key,
                {
                    "name": line["name"],
                    "nummern": [],
                    "person_id": line["person_id"],
                    "player_id": None,
                    "vorname": None,
                    "nachname": None,
                    "spiele": 0,
                    "punkte": 0,
                    "dreier": 0,
                    "fw_made": 0,
                    "fw_attempted": 0,
                    "fouls": 0,
                },
            )
            if line["anonym"]:
                if not anon_in_game:
                    row["spiele"] += 1
                    anon_in_game = True
            else:
                row["spiele"] += 1
                row["name"] = line["name"] or row["name"]
                row["nummern"].append(line["nummer"])
                row["player_id"] = line["player_id"] or row["player_id"]
                row["vorname"] = line["vorname"] or row["vorname"]
                row["nachname"] = line["nachname"] or row["nachname"]
            for k in ("punkte", "dreier", "fw_made", "fw_attempted", "fouls"):
                row[k] += line[k]

    def out(row: dict[str, Any], rank: int | None, anonymous: bool) -> dict[str, Any]:
        return {
            "platz": rank,
            "name": row["name"],
            "nummer": pick_jersey_number(row["nummern"]),
            "person_id": row["person_id"],
            "spiele": row["spiele"],
            "punkte": row["punkte"],
            "schnitt": _schnitt(row["punkte"], row["spiele"]),
            "dreier": row["dreier"],
            "freiwuerfe": f"{row['fw_made']}/{row['fw_attempted']}",
            "fouls": row["fouls"],
            "ist_spieler": (not anonymous) and person_id is not None and row["person_id"] == person_id,
        }

    named = [r for k, r in totals.items() if k != "anonym"]
    named.sort(key=lambda r: (-r["punkte"], -(_schnitt(r["punkte"], r["spiele"]) or 0), r["name"]))
    spieler = []
    rank = 0
    last_points = None
    for i, row in enumerate(named, 1):
        if row["punkte"] != last_points:
            rank, last_points = i, row["punkte"]
        spieler.append(out(row, rank, False))
    if "anonym" in totals:
        spieler.append(out(totals["anonym"], None, True))

    newest = ordered[-1][0] if ordered else None
    players = {
        k: {"player_id": r["player_id"], "vorname": r["vorname"], "nachname": r["nachname"]}
        for k, r in totals.items()
        if k != "anonym"
    }
    last_lines = ordered[-1][1] if ordered else []
    last_points_player = None
    if person_id is not None:
        for line in last_lines:
            if not line["anonym"] and line["person_id"] == person_id:
                last_points_player = (last_points_player or 0) + line["punkte"]
    return {
        "spiele_mit_statistik": len(ordered),
        "spieler": spieler,
        "stand": newest.day.isoformat() if newest and newest.day else None,
        "quelle": STATS_SOURCE,
        "players": players,  # internal: person_id -> ids/names (not an attribute)
        "letztes_spiel_punkte": last_points_player,
        "letztes_spiel_datum": newest.day.isoformat() if newest and newest.day else None,
    }


# --------------------------------------------------------------------------- league scorers page

_ROW_RE = re.compile(r"<tr[^>]*>(.*?)</tr>", re.S | re.I)
_CELL_RE = re.compile(r"<td[^>]*class=['\"]sportItem(?:Even|Odd)['\"][^>]*>(.*?)</td>", re.S | re.I)
_STAND_RE = re.compile(r"Stand:\s*(\d{1,2})\.(\d{1,2})\.(\d{4})")


def _clean(cell: str) -> str:
    text = html.unescape(re.sub(r"<[^>]+>", "", cell))
    return " ".join(text.replace("\xa0", " ").split())


def decode_page(body: bytes, charset: str | None) -> str:
    """Decode the statistics page: declared charset, else latin-1 (DBB's old default)."""
    for enc in (charset, "utf-8", "latin-1"):
        if not enc:
            continue
        try:
            return body.decode(enc)
        except (LookupError, UnicodeDecodeError):
            continue
    return body.decode("latin-1", errors="replace")


def parse_league_scorers(page: str) -> dict[str, Any]:
    """Rows (Rang, Nachname, Vorname, Mannschaft, Punkte, Spiele, Schnitt) and "Stand"."""
    rows = []
    for tr in _ROW_RE.findall(page):
        cells = [_clean(c) for c in _CELL_RE.findall(tr)]
        if len(cells) != 7:
            continue
        try:
            rank = int(cells[0].rstrip("."))
            points = int(cells[4])
            games = int(cells[5])
            avg = float(cells[6].replace(",", "."))
        except ValueError:
            continue
        rows.append(
            {
                "rang": rank,
                "nachname": cells[1],
                "vorname": cells[2],
                "team": cells[3],
                "punkte": points,
                "spiele": games,
                "schnitt": avg,
            }
        )
    stand = None
    found = _STAND_RE.search(page)
    if found:
        day, month, year = (int(x) for x in found.groups())
        try:
            stand = date(year, month, day).isoformat()
        except ValueError:
            stand = None
    return {"rows": rows, "stand": stand}


def _norm(text: str | None) -> str:
    return " ".join((text or "").split()).casefold()


def league_rank(
    scorers: dict[str, Any] | None, nachname: str | None, vorname: str | None, team: str | None
) -> tuple[int | None, int | None]:
    """(rank, number of players on the page) of a player; rank None if not found."""
    if not scorers:
        return None, None
    rows = scorers.get("rows") or []
    for row in rows:
        if (
            _norm(row["nachname"]) == _norm(nachname)
            and _norm(row["vorname"]) == _norm(vorname)
            and _norm(row["team"]) == _norm(team)
        ):
            return row["rang"], len(rows)
    return None, len(rows) if rows else None


def player_summary(
    stats: dict[str, Any] | None,
    person_id: int,
    scorers: dict[str, Any] | None = None,
    team: str | None = None,
) -> dict[str, Any]:
    """State and attributes of the configured player (``spieler_schnitt``).

    The league rank is looked up on the scorers page by surname, first name
    and team name (the page has no player IDs).
    """
    stats = stats or {}
    row = next((r for r in stats.get("spieler") or [] if r.get("ist_spieler")), None)
    if row is None:
        return {"schnitt": None, "person_id": person_id, "hinweis": PLAYER_NOT_FOUND}
    info = (stats.get("players") or {}).get(person_id) or {}
    rang, anzahl = league_rank(scorers, info.get("nachname"), info.get("vorname"), team)
    return {
        "schnitt": row["schnitt"],
        "name": row["name"],
        "person_id": person_id,
        "player_id": info.get("player_id"),
        "nummer": row["nummer"],
        "punkte": row["punkte"],
        "spiele": row["spiele"],
        "dreier": row["dreier"],
        "freiwuerfe": row["freiwuerfe"],
        "fouls": row["fouls"],
        "team_rang": row["platz"],
        "liga_rang": rang,
        "liga_anzahl_spieler": anzahl if rang is not None else None,
        "letztes_spiel_punkte": stats.get("letztes_spiel_punkte"),
        "letztes_spiel_datum": stats.get("letztes_spiel_datum"),
    }
