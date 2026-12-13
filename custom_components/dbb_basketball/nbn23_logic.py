"""Pure, Home-Assistant-free logic for the DBB.Scores (NBN23) data.

Works on the decoded GraphQL answers of ``https://internal.nbn23.app/graphql``
(recorded examples: ``tests/fixtures/nbn23_*``) and is unit tested in
``tests/test_nbn23.py``. IDs: competitionFid = DBB ligaId, team fid = DBB
seasonTeamId, match fid = DBB matchId, player fid = DBB playerId.

Privacy: player photos are never read; players without a name (NBN23 name
"" + lastName "Player") are never shown individually, only summed into one
"Anonyme Spieler" row.
"""

from __future__ import annotations

import base64
import json
import re
from datetime import date, datetime, timedelta, timezone, tzinfo
from decimal import ROUND_HALF_UP, Decimal
from typing import Any

ANONYMOUS_NAME = "Anonyme Spieler"
SOURCE_NBN23 = "DBB.Scores (Spielbericht)"
SOURCE_DBB = "DBB (offiziell)"
PLAYER_NOT_FOUND = "Spieler nicht gefunden"

# Live game
LIVE_LEAD = timedelta(minutes=60)  # "vor_spiel" and polling start 60 min before kickoff
LIVE_MAX = timedelta(hours=3)  # ... and ends at the latest 3 h after kickoff
FINISHED_SHOWN = timedelta(minutes=90)  # "beendet" for 90 min after the end
LIVE_POLL = timedelta(seconds=60)  # Match and MatchBoxscore, as the app
PRE_POLL = timedelta(minutes=10)  # before the game: Match every 10 min ...
PRE_FAST = timedelta(minutes=5)  # ... and every 60 s from kickoff - 5 min
IDLE_MAX = timedelta(hours=6)
IDLE_MIN = timedelta(seconds=60)

STATE_NONE = "kein_spiel"
STATE_BEFORE = "vor_spiel"
STATE_RUNNING = "laeuft"
STATE_FINISHED = "beendet"
LIVE_STATES = [STATE_NONE, STATE_BEFORE, STATE_RUNNING, STATE_FINISHED]

STATUS_NOT_STARTED = "NOT_STARTED"
STATUS_LIVE = "LIVE"
STATUS_FINISHED = "FINISHED"  # end of the game (event EOM), final score
STATUS_CLOSED = "CLOSED"  # scoresheet closed, ~2 min later (event CLOSE)
# Seen live 2026-12-13: NOT_STARTED -> LIVE -> FINISHED -> CLOSED.
# Raw statuses that mean "over" or "not played"; everything else that is not
# NOT_STARTED counts as running.
_FINISHED = {"CLOSED", "FINISHED", "ENDED", "FINAL"}
_OFF = {"CANCELLED", "CANCELED", "POSTPONED", "SUSPENDED", "ABANDONED"}


# DBB.Scores requests: backoff after 5xx / network errors: 1, 5, 15 min, then
# hourly (no request meanwhile); log excerpt of a failed answer body
BACKOFF_STEPS = (60, 300, 900, 3600)
BODY_EXCERPT = 200


# --------------------------------------------------------------------------- helpers


def token_expiry(token: str | None) -> float | None:
    """``exp`` claim (unix time) of a JWT, None when it cannot be read.

    Only the expiry is read; the token itself is never logged.
    """
    if not token or token.count(".") != 2:
        return None
    try:
        part = token.split(".")[1]
        claims = json.loads(base64.urlsafe_b64decode(part + "=" * (-len(part) % 4)))
        return float(claims["exp"])
    except (ValueError, KeyError, TypeError):
        return None


def body_excerpt(text: str | None, limit: int = BODY_EXCERPT) -> str:
    """First characters of an answer body on one line (for the log)."""
    return " ".join((text or "").split())[:limit]


def backoff_delay(failures: int) -> int:
    """Seconds to wait after ``failures`` consecutive 5xx / network errors (>= 1)."""
    return BACKOFF_STEPS[min(max(failures, 1), len(BACKOFF_STEPS)) - 1]


# DBB.Scores app identity (from the app's own requests, Proxyman 2026-12-13)
PACKAGE_NAME = "com.nbn23.germanapp"
PACKAGE_VERSION = "2.17.0"
APP_PLATFORM = "IOS"
APP_PLATFORM_VERSION = "27.2"
APP_LANGUAGE = "EN"
ACCEPT_ENCODING_BR = "gzip, deflate, br"
ACCEPT_ENCODING = "gzip, deflate"


def device_header_id(device_id: str) -> str:
    """``x-device-id`` as the app sends it: an UPPERCASE UUID."""
    return (device_id or "").strip().upper()


def request_headers(
    token: str,
    device_id: str,
    uid: str,
    set_device: bool = False,
    brotli: bool = True,
) -> dict[str, str]:
    """The app's request headers, in the app's order.

    ``Host`` and ``Content-Length`` are added by the HTTP client. A device
    registration (``CreateUser``) sends ``x-set-device-id: true`` and no
    ``x-user-premium``. ``brotli`` False drops ``br`` from Accept-Encoding when
    the client cannot decode it.
    """
    headers = {"x-package-name": PACKAGE_NAME, "Accept": "*/*"}
    if not set_device:
        headers["x-user-premium"] = "false"
    headers.update(
        {
            "Authorization": f"Bearer {token}",
            "Accept-Encoding": ACCEPT_ENCODING_BR if brotli else ACCEPT_ENCODING,
            "Accept-Language": "en-US,en;q=0.9",
            "Content-Type": "application/json",
            "User-Agent": f"{PACKAGE_NAME}/{PACKAGE_VERSION} (uid={uid})",
            "x-device-id": device_header_id(device_id),
            "Connection": "keep-alive",
            "x-package-version": PACKAGE_VERSION,
        }
    )
    if set_device:
        headers["x-set-device-id"] = "true"
    return headers


APP_USER_AGENT_PREFIX = f"{PACKAGE_NAME}/"


DIAG_BODY_CHARS = 60  # nbn23_diagnose: body characters logged per variant


def redact_user_agent(user_agent: str | None) -> str:
    """User-Agent for the log with the uid replaced by ``<uid>`` (the uid is a secret)."""
    return re.sub(r"\(uid=[^)]*\)", "(uid=<uid>)", user_agent or "")


def sent_headers_check(headers: Any) -> tuple[list[str], bool]:
    """Names of the headers that went on the wire and whether ``User-Agent`` is the app's.

    Only names and a prefix check: never values (Authorization, x-device-id and
    the uid in the User-Agent are secrets).
    """
    names: list[str] = []
    user_agent = ""
    for name, value in headers.items():
        names.append(name)
        if name.lower() == "user-agent" and not user_agent:
            user_agent = value or ""
    return names, user_agent.startswith(APP_USER_AGENT_PREFIX)


def create_user_variables(name: str | None, email: str, email_verified: bool | None) -> dict[str, Any]:
    """Variables of the app's ``CreateUser`` (device registration).

    ``name`` falls back to the part of the e-mail before "@";
    ``email_verified`` unknown counts as True. Never logged.
    """
    email = (email or "").strip()
    return {
        "user": {
            "name": (name or "").strip() or email.split("@")[0],
            "email": email,
            "provider": "CUSTOM",
            "pushToken": None,
            "appVersion": PACKAGE_VERSION,
            "language": APP_LANGUAGE,
            "platform": APP_PLATFORM,
            "platformVersion": APP_PLATFORM_VERSION,
            "emailVerified": True if email_verified is None else bool(email_verified),
            "privacyPolicy": True,
            "businessCommunications": False,
            "dataTransfer": False,
            "marketingSegmentation": False,
        }
    }


def needs_device_registration(status: int, payload: Any) -> bool:
    """Only 403 ``user-concurrency`` (a 502 comes from a missing/foreign User-Agent, not the device)."""
    return status == 403 and isinstance(payload, dict) and payload.get("message") == "user-concurrency"


def upsert_user_ok(payload: Any) -> bool:
    """``{"data": {"upsertUser": true}}``."""
    return isinstance(payload, dict) and (payload.get("data") or {}).get("upsertUser") is True



def round1(value: float | int | None) -> float | None:
    """Round half up to 1 decimal (26.25 -> 26.3; Python's round gives 26.2)."""
    if value is None:
        return None
    return float(Decimal(str(value)).quantize(Decimal("0.1"), rounding=ROUND_HALF_UP))


def _int(value: Any) -> int:
    try:
        return int(value or 0)
    except (TypeError, ValueError):
        return 0


def is_anonymous(name: str | None, last_name: str | None) -> bool:
    full = f"{name or ''} {last_name or ''}".strip()
    return full in ("", "Player")


def display_name(name: str | None, last_name: str | None) -> str:
    return " ".join(p.strip() for p in (name, last_name) if p and p.strip())


def parse_date(value: str | None) -> datetime | None:
    """NBN23 dates are UTC ISO strings like ``2026-12-13T08:00:00.000Z``."""
    if not value:
        return None
    try:
        parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError:
        return None
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=timezone.utc)
    return parsed


def season_team_id(raw_matches: list[dict[str, Any]] | None, team_id: int) -> str | None:
    """The team's DBB ``seasonTeamId`` (= NBN23 team fid) from the league schedule."""
    for raw in raw_matches or []:
        for side in ("homeTeam", "guestTeam"):
            team = raw.get(side) or {}
            if team.get("teamPermanentId") == team_id and team.get("seasonTeamId"):
                return str(team["seasonTeamId"])
    return None


def _data(response: dict[str, Any] | None, key: str) -> Any:
    return ((response or {}).get("data") or {}).get(key)


def team_object(response: dict[str, Any] | None) -> dict[str, Any] | None:
    """``getTeam`` returns ``team`` as a list with one element."""
    team = _data(response, "team")
    if isinstance(team, list):
        return team[0] if team else None
    return team if isinstance(team, dict) else None


def schedule_matches(response: dict[str, Any] | None) -> list[dict[str, Any]]:
    matches = _data(response, "teamMatch")
    return [m for m in matches or [] if isinstance(m, dict)]


def status_of(match: dict[str, Any] | None) -> str | None:
    return ((match or {}).get("timeStatus") or {}).get("status")


def closed_matches(matches: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """CLOSED matches, oldest first."""
    closed = [m for m in matches if status_of(m) in _FINISHED and parse_date(m.get("date"))]
    return sorted(closed, key=lambda m: parse_date(m.get("date")))  # type: ignore[arg-type,return-value]


def latest_closed(matches: list[dict[str, Any]]) -> dict[str, Any] | None:
    closed = closed_matches(matches)
    return closed[-1] if closed else None


def is_home(match: dict[str, Any], team_fid: str) -> bool:
    return str(((match.get("homeTeam") or {}).get("id"))) == str(team_fid)


def boxscore_players(response: dict[str, Any] | None, home: bool) -> list[dict[str, Any]] | None:
    """Players of one side from ``MatchBoxscore``; None when there is no box score."""
    match = _data(response, "matchBy")
    if isinstance(match, list):
        match = match[0] if match else None
    box = (match or {}).get("boxscore")
    if not box:
        return None
    side = box.get("homeTeam" if home else "awayTeam") or {}
    out = []
    for entry in side.get("players") or []:
        player = entry.get("player") or {}
        stats = entry.get("stats") or {}
        out.append(
            {
                "fid": str(player.get("fid")) if player.get("fid") is not None else None,
                "name": player.get("name"),
                "lastName": player.get("lastName"),
                "number": player.get("number"),
                "points": stats.get("points"),
                "fouls": stats.get("fouls"),
            }
        )
    return out


# --------------------------------------------------------------------------- statistics


def _rank(rows: list[dict[str, Any]]) -> None:
    rows.sort(key=lambda r: (-r["punkte"], -(r["schnitt"] or 0), r["name"]))
    rank, last = 0, None
    for i, row in enumerate(rows, 1):
        if row["punkte"] != last:
            rank, last = i, row["punkte"]
        row["platz"] = rank


def build_statistics(
    team_response: dict[str, Any] | None,
    boxscores_response: dict[str, Any] | None,
    schedule_response: dict[str, Any] | None,
    last_box: list[dict[str, Any]] | None,
    player_fid: str | None,
    tz: tzinfo,
) -> dict[str, Any]:
    """Scoresheet statistics of a team (``spielerstatistik``).

    ``team_response``: ``getTeam`` (names, games, points per game);
    ``boxscores_response``: ``BoxscoresByTeam`` (totals per player; None if
    not available: then points come from games x points per game and the
    shooting/foul columns stay empty); ``last_box``: own players of the
    latest CLOSED match (``boxscore_players``) for numbers and the last
    game's points. Raises ValueError when the answer has an unexpected shape.
    """
    team = team_object(team_response)
    if team is None or not isinstance(team.get("players"), list):
        raise ValueError("getTeam: no team/players in the answer")
    people: dict[str, dict[str, Any]] = {}
    for p in team["players"]:
        fid = str(p.get("fid"))
        people[fid] = {
            "name": p.get("name"),
            "lastName": p.get("lastName"),
            "games": _int((p.get("stats") or {}).get("games")),
            "ppg": (p.get("stats") or {}).get("pointsPerGame") or 0,
        }

    numbers = {
        p["fid"]: str(p["number"])
        for p in last_box or []
        if p.get("fid") and p.get("number") not in (None, "")
    }
    lines: list[dict[str, Any]] = []
    box_rows = _data(boxscores_response, "teamBoxscores")
    if isinstance(box_rows, list):
        for r in box_rows:
            fid = str(r.get("playerFid"))
            made = _int(r.get("freeThrowsMade"))
            lines.append(
                {
                    "fid": fid,
                    "spiele": _int(r.get("games")),
                    "punkte": _int(r.get("points")),
                    "dreier": _int(r.get("outArcThrowsMade")),
                    "fw_made": made,
                    "fw_attempted": made + _int(r.get("freeThrowsFailed")),
                    "fouls": _int(r.get("fouls")),
                }
            )
    else:
        for fid, p in people.items():
            lines.append(
                {
                    "fid": fid,
                    "spiele": p["games"],
                    "punkte": int(Decimal(str(p["games"] * p["ppg"])).quantize(Decimal("1"), rounding=ROUND_HALF_UP)),
                    "dreier": None,
                    "fw_made": None,
                    "fw_attempted": None,
                    "fouls": None,
                }
            )

    def total(a: int | None, b: int | None) -> int | None:
        return None if a is None or b is None else a + b

    named: list[dict[str, Any]] = []
    anon: dict[str, Any] | None = None
    for line in lines:
        if line["spiele"] <= 0:
            continue
        person = people.get(line["fid"])
        if person is None or is_anonymous(person["name"], person["lastName"]):
            if anon is None:
                anon = dict(line)
            else:
                # Games of the anonymous row: the most any of them played
                # (the games they share are not known).
                anon["spiele"] = max(anon["spiele"], line["spiele"])
                for k in ("punkte", "dreier", "fw_made", "fw_attempted", "fouls"):
                    anon[k] = total(anon[k], line[k])
            continue
        named.append({**line, "name": display_name(person["name"], person["lastName"])})

    def out(line: dict[str, Any], anonymous: bool) -> dict[str, Any]:
        fw = None
        if line["fw_made"] is not None:
            fw = f"{line['fw_made']}/{line['fw_attempted']}"
        return {
            "platz": None,
            "name": ANONYMOUS_NAME if anonymous else line["name"],
            "nummer": None if anonymous else numbers.get(line["fid"]),
            "person_id": None,
            "player_id": None if anonymous else line["fid"],
            "spiele": line["spiele"],
            "punkte": line["punkte"],
            "schnitt": round1(line["punkte"] / line["spiele"]) if line["spiele"] else None,
            "dreier": line["dreier"],
            "freiwuerfe": fw,
            "fouls": line["fouls"],
            "ist_spieler": (not anonymous) and player_fid is not None and line["fid"] == str(player_fid),
        }

    spieler = [out(line, False) for line in named]
    _rank(spieler)
    if anon is not None:
        spieler.append(out(anon, True))

    matches = schedule_matches(schedule_response)
    closed = closed_matches(matches)
    newest = closed[-1] if closed else None
    newest_day = None
    if newest is not None:
        newest_day = parse_date(newest.get("date")).astimezone(tz).date().isoformat()  # type: ignore[union-attr]

    last_points = None
    status = None
    if player_fid is not None and last_box is not None:
        mine = [p for p in last_box if p.get("fid") == str(player_fid)]
        if mine:
            last_points = sum(_int(p.get("points")) for p in mine)
            status = "erfasst"
        else:
            status = "nicht gespielt"
    return {
        "spiele_mit_statistik": len(closed),
        "spieler": spieler,
        "stand": newest_day,
        "quelle": SOURCE_NBN23,
        "ausstehend": 0,
        "ausstehend_spiele": [],
        "letztes_spiel_punkte": last_points,
        "letztes_spiel_datum": newest_day,
        "letztes_spiel_status": status,
    }


def player_summary(
    stats: dict[str, Any],
    player_info_response: dict[str, Any] | None,
    player_fid: str,
    person_id: int | None,
) -> dict[str, Any]:
    """State and attributes of ``spieler_schnitt`` from NBN23 (without league rank/DBB values).

    The player's own totals come from ``GetPlayerInfo``; the team list
    (``stats["spieler"]``) gives the team rank and the jersey number.
    """
    row = next((r for r in stats.get("spieler") or [] if r.get("ist_spieler")), None)
    player = _data(player_info_response, "player")
    if isinstance(player, list):
        player = player[0] if player else None
    pstats = (player or {}).get("stats") or {}
    games = _int(pstats.get("games"))
    if not player or games <= 0:
        if row is None:
            return {"schnitt": None, "person_id": person_id, "hinweis": PLAYER_NOT_FOUND, "quelle": SOURCE_NBN23}
        punkte, spiele = row["punkte"], row["spiele"]
        dreier, fw, fouls = row["dreier"], row["freiwuerfe"], row["fouls"]
        schnitt = row["schnitt"]
        name = row["name"]
        vorname = nachname = None
    else:
        made = _int(pstats.get("freeThrowsMade"))
        punkte, spiele = _int(pstats.get("points")), games
        dreier = _int(pstats.get("outArcThrowsMade"))
        fw = f"{made}/{made + _int(pstats.get('freeThrowsFail'))}"
        fouls = _int(pstats.get("fouls"))
        ppg = pstats.get("pointsPerGame")
        schnitt = round1(ppg) if ppg is not None else round1(punkte / spiele)
        vorname, nachname = player.get("name"), player.get("lastName")
        name = display_name(vorname, nachname)
    return {
        "schnitt": schnitt,
        "name": name,
        "vorname": vorname,
        "nachname": nachname,
        "person_id": person_id,
        "player_id": str(player_fid),
        "nummer": row["nummer"] if row else None,
        "punkte": punkte,
        "spiele": spiele,
        "dreier": dreier,
        "freiwuerfe": fw,
        "fouls": fouls,
        "team_rang": row["platz"] if row else None,
        "letztes_spiel_punkte": stats.get("letztes_spiel_punkte"),
        "letztes_spiel_datum": stats.get("letztes_spiel_datum"),
        "letztes_spiel_status": stats.get("letztes_spiel_status"),
        "statistik_ausstehend": [],
        "quelle": SOURCE_NBN23,
    }


# --------------------------------------------------------------------------- live game


def live_window_game(
    kickoffs: list[tuple[int, datetime]], now: datetime, done: set[int] | None = None
) -> tuple[int, datetime] | None:
    """The game whose live window (kickoff - 60 min .. kickoff + 3 h) contains ``now``.

    ``done``: match IDs already seen CLOSED (no more polling for them).
    """
    done = done or set()
    for match_id, kickoff in sorted(kickoffs, key=lambda k: k[1]):
        if match_id in done:
            continue
        if kickoff - LIVE_LEAD <= now <= kickoff + LIVE_MAX:
            return match_id, kickoff
    return None


def live_state(raw_status: str | None, closed_at: datetime | None, now: datetime) -> str:
    """Map NBN23 ``timeStatus.status`` to the sensor state (only called in the live window)."""
    if raw_status is None:
        return STATE_NONE
    status = raw_status.upper()
    if status in _FINISHED:
        if closed_at is not None and now - closed_at > FINISHED_SHOWN:
            return STATE_NONE
        return STATE_FINISHED
    if status in _OFF:
        return STATE_NONE
    if status == STATUS_NOT_STARTED:
        return STATE_BEFORE
    return STATE_RUNNING


def is_finished_status(raw_status: str | None) -> bool:
    return (raw_status or "").upper() in _FINISHED


def next_live_interval(
    kickoffs: list[tuple[int, datetime]],
    now: datetime,
    polling: bool,
    finished_until: datetime | None = None,
    done: set[int] | None = None,
) -> timedelta:
    """Interval of the live coordinator.

    60 s while a game is polled; otherwise wake up at the next event (end of
    the "beendet" display or the start of the next live window), between
    60 s and 6 h. Outside the live window the wake-up makes no NBN23 call.
    """
    if polling:
        return LIVE_POLL
    events = []
    if finished_until is not None and finished_until > now:
        events.append(finished_until)
    done = done or set()
    for match_id, kickoff in kickoffs:
        if match_id in done:
            continue
        start = kickoff - LIVE_LEAD
        if start > now:
            events.append(start)
    if not events:
        return IDLE_MAX
    wait = min(events) - now
    return max(IDLE_MIN, min(IDLE_MAX, wait))


def pre_game_interval(kickoff: datetime, now: datetime) -> timedelta:
    """Poll interval while the game has not started (state ``vor_spiel``).

    Every 10 min until kickoff - 5 min (shorter if that point comes first),
    then every 60 s, as the app.
    """
    fast_from = kickoff - PRE_FAST
    if now >= fast_from:
        return LIVE_POLL
    return max(LIVE_POLL, min(PRE_POLL, fast_from - now))


def window_times(
    kickoff: datetime, now: datetime, state: str, ended_at: datetime | None
) -> dict[str, Any]:
    """Time attributes of ``live_spiel``: ``anpfiff``, ``sekunden_bis_anpfiff``
    (only while ``vor_spiel``), ``beendet_um`` and ``ausblenden_um`` (end + 90 min)."""
    return {
        "anpfiff": kickoff.isoformat(),
        "sekunden_bis_anpfiff": (
            max(0, int((kickoff - now).total_seconds())) if state == STATE_BEFORE else None
        ),
        "beendet_um": ended_at.isoformat() if ended_at else None,
        "ausblenden_um": (ended_at + FINISHED_SHOWN).isoformat() if ended_at else None,
    }


def is_closed_status(raw_status: str | None) -> bool:
    return (raw_status or "").upper() == STATUS_CLOSED


def match_entry(response: dict[str, Any] | None) -> dict[str, Any] | None:
    """The match of a ``Match`` / ``MatchBoxscore`` answer (``matchBy`` is a list)."""
    match = _data(response, "matchBy")
    if isinstance(match, list):
        match = match[0] if match else None
    return match if isinstance(match, dict) else None


def format_clock(ms: Any) -> str | None:
    """``timeStatus.time`` (milliseconds left in the period) as "M:SS"; None when 0/missing."""
    try:
        total = int(ms) // 1000
    except (TypeError, ValueError):
        return None
    if total <= 0:
        return None
    return f"{total // 60}:{total % 60:02d}"


def boxscore_completed_periods(response: dict[str, Any] | None) -> int | None:
    """Completed periods from the ``MatchBoxscore`` events (EOQ/EOM, ``payload.period``)."""
    match = match_entry(response)
    if match is None or not isinstance(match.get("events"), list):
        return None
    periods = [
        _int((e.get("payload") or {}).get("period"))
        for e in match["events"]
        if isinstance(e, dict)
    ]
    return max(periods, default=0)


def completed_periods(match: dict[str, Any] | None, box_periods: int | None = None) -> int:
    """Number of completed periods: EOQ/EOM events of ``Match``, the box score
    events or the number of partial scores, whichever is highest."""
    match = match or {}
    events = [e.get("code") for e in match.get("events") or [] if isinstance(e, dict)]
    from_events = sum(1 for code in events if code in ("EOQ", "EOM"))
    # EOM closes the last period, which has no EOQ of its own.
    partials = len(((match.get("scores") or {}).get("partials")) or [])
    return max(from_events, partials, box_periods or 0)


def live_change_key(match: dict[str, Any] | None, box_periods: int | None) -> tuple[Any, ...]:
    """What makes a new box score worth parsing: completed periods, status, total score."""
    match = match or {}
    total = ((match.get("scores") or {}).get("total")) or {}
    return (
        completed_periods(match, box_periods),
        status_of(match),
        total.get("homeScore"),
        total.get("awayScore"),
    )


def boxscore_needs_parse(
    key: tuple[Any, ...], last_key: tuple[Any, ...] | None, have_players: bool
) -> bool:
    """Parse the polled box score only when ``live_change_key`` changed (or none yet)."""
    return not have_players or key != last_key


def stats_trigger(raw_status: str | None) -> str | None:
    """Statistics refresh point of a live game: "FINISHED" (final whistle) or
    "CLOSED" (scoresheet closed), each once per match; None while not over."""
    status = (raw_status or "").upper()
    if status == STATUS_CLOSED:
        return STATUS_CLOSED
    if status in _FINISHED:
        return STATUS_FINISHED
    return None


def live_attributes(
    match: dict[str, Any] | None,
    team_fid: str,
    own_players: list[dict[str, Any]] | None,
    player_fid: str | None,
    box_periods: int | None = None,
) -> dict[str, Any]:
    """Attributes of ``live_spiel`` from the ``Match`` answer and the own box score players.

    With a free account the score and the partials update only at the end of
    each period; ``stand_nach_viertel`` says which period the score belongs to.
    The clock (``timeStatus.time``) and the period update live.
    """
    match = match or {}
    home = is_home(match, team_fid) if match.get("homeTeam") else None
    home_name = (match.get("homeTeam") or {}).get("name")
    away_name = (match.get("awayTeam") or {}).get("name")
    total = ((match.get("scores") or {}).get("total")) or {}
    ph, pa = total.get("homeScore"), total.get("awayScore")
    time_status = match.get("timeStatus") or {}
    raw = time_status.get("status")
    period = time_status.get("period")
    partials = []
    for p in ((match.get("scores") or {}).get("partials") or []):
        h, a = p.get("homeScore"), p.get("awayScore")
        own_p, opp_p = (h, a) if home is not False else (a, h)
        partials.append({"viertel": p.get("period"), "eigene": own_p, "gegner": opp_p})
    score = None
    if ph is not None and pa is not None and home is not None:
        own, opp = (ph, pa) if home else (pa, ph)
        score = f"{own}:{opp}"
    clock = format_clock(time_status.get("time"))
    state = live_state(raw, None, datetime.now(timezone.utc))
    viertel_text = None
    if state == STATE_FINISHED:
        viertel_text = "Ende"
    elif state == STATE_RUNNING and period is not None:
        viertel_text = f"Viertel {period}" + (f" · {clock}" if clock else "")
    done = completed_periods(match, box_periods) if match else None
    player_points = player_fouls = None
    if player_fid is not None and own_players:
        mine = [p for p in own_players if p.get("fid") == str(player_fid)]
        if mine:
            player_points = sum(_int(p.get("points")) for p in mine)
            fouls = [p.get("fouls") for p in mine if p.get("fouls") is not None]
            player_fouls = sum(_int(f) for f in fouls) if fouls else None
    return {
        "spiel_id": match.get("fid"),
        "gegner": (away_name if home else home_name) if home is not None else None,
        "heimspiel": home,
        "spielstand": score,
        "heim": home_name,
        "gast": away_name,
        "punkte_heim": ph,
        "punkte_gast": pa,
        "viertel": period,
        "viertel_text": viertel_text,
        "restzeit": clock,
        "abgeschlossene_viertel": done,
        "stand_nach_viertel": done or None,
        "periodenzahl": (match.get("configuration") or {}).get("periodNum"),
        "zeit": time_status.get("time"),
        "viertel_ergebnisse": partials,
        "spieler_punkte": player_points,
        "spieler_fouls": player_fouls,
        "status_roh": raw,
    }


def local_day(value: str | None, tz: tzinfo) -> date | None:
    parsed = parse_date(value)
    return parsed.astimezone(tz).date() if parsed else None
