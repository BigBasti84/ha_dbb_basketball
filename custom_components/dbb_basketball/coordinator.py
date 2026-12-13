"""Data update coordinator: one per team (config entry)."""

from __future__ import annotations

import logging
from collections.abc import Callable
from datetime import datetime
from typing import Any

from homeassistant.config_entries import ConfigEntry
from homeassistant.components import persistent_notification
from homeassistant.core import HomeAssistant, callback
from homeassistant.helpers.aiohttp_client import async_get_clientsession
from homeassistant.helpers.event import async_call_later
from homeassistant.helpers.update_coordinator import DataUpdateCoordinator, UpdateFailed
from homeassistant.util import dt as dt_util

from . import logic, nbn23_logic
from .api import DbbApi, DbbApiError
from .const import CONF_NBN23_PLAYER_FID, CONF_PLAYER_PERSON_ID, CONF_TEAM_ID, DATA_ACCOUNT, DOMAIN
from .nbn23 import Nbn23Account, Nbn23AuthError, Nbn23Error, Nbn23GraphQLError

_LOGGER = logging.getLogger(__name__)

AUTH_NOTIFICATION_ID = f"{DOMAIN}_nbn23_auth"


def get_account(hass: HomeAssistant) -> Nbn23Account | None:
    """The DBB.Scores account, if set up and its sign-in is valid."""
    account = hass.data.get(DATA_ACCOUNT)
    if account is None or account.auth_failed:
        return None
    return account


@callback
def account_auth_failed(hass: HomeAssistant) -> None:
    """Refresh token rejected: start the reauth flow and notify once."""
    account = hass.data.get(DATA_ACCOUNT)
    if account is None or getattr(account, "reauth_started", False):
        return
    account.reauth_started = True
    _LOGGER.warning("DBB.Scores sign-in expired; statistics use the DBB data until the account is signed in again")
    entry = hass.config_entries.async_get_entry(account.entry_id) if account.entry_id else None
    if entry is not None:
        entry.async_start_reauth(hass)
    persistent_notification.async_create(
        hass,
        "Die Anmeldung beim DBB.Scores-Konto ist abgelaufen. Bitte unter Einstellungen → Geräte & Dienste → "
        "DBB Basketball → DBB.Scores-Konto neu anmelden. Bis dahin kommen die Statistiken aus den DBB-Daten.",
        title="DBB.Scores-Anmeldung abgelaufen",
        notification_id=AUTH_NOTIFICATION_ID,
    )


class DbbCoordinator(DataUpdateCoordinator[dict[str, Any]]):
    """League data (results, table, matchdays) of one team."""

    config_entry: ConfigEntry

    def __init__(self, hass: HomeAssistant, entry: ConfigEntry) -> None:
        super().__init__(
            hass,
            _LOGGER,
            config_entry=entry,
            name=f"{DOMAIN} {entry.title}",
            update_interval=logic.INTERVAL_DEFAULT,
        )
        self.team_id: int = int(entry.data[CONF_TEAM_ID])
        self.api = DbbApi(async_get_clientsession(hass))
        person = entry.options.get(CONF_PLAYER_PERSON_ID)
        self.player_person_id: int | None = int(person) if person else None
        fid = entry.options.get(CONF_NBN23_PLAYER_FID)
        self.nbn23_player_fid: str | None = str(fid).strip() if fid else None
        # Inputs of the statistics/live coordinators, set on every successful refresh.
        self.liga_id: int | None = None
        self.season_team_id: str | None = None  # = DBB.Scores (NBN23) team fid
        self.matches: list[logic.Match] = []
        self.stats: DbbStatsCoordinator | None = None
        self.live: DbbLiveCoordinator | None = None

    async def _async_update_data(self) -> dict[str, Any]:
        try:
            # The league ID changes every season; resolve it on every refresh.
            team = await self.api.team_matches(self.team_id)
            league = logic.pick_league(team.get("matches"))
            if league is None:
                raise UpdateFailed(f"Team {self.team_id}: no league found (new season not set up yet?)")
            liga_id = int(league["ligaId"])
            schedule = await self.api.schedule(liga_id)
            table = await self.api.table(liga_id)
        except DbbApiError as err:
            raise UpdateFailed(str(err)) from err

        # The table endpoint has the more complete ligaData (actualMatchDay etc.).
        league = (table.get("ligaData") or schedule.get("ligaData") or league)
        now = dt_util.now()
        state = logic.build_state(
            self.team_id, league, schedule.get("matches"), table.get("tabelle"), now
        )
        if state["team"] is None:
            state["team"] = (team.get("team") or {}).get("teamName")
        interval = state.pop("interval")
        if interval != self.update_interval:
            _LOGGER.debug("%s: polling every %s", self.name, interval)
            self.update_interval = interval
        state["hat_statistik"] = logic.league_has_statistics(league)
        self.liga_id = liga_id
        self.season_team_id = nbn23_logic.season_team_id(schedule.get("matches"), self.team_id)
        self.matches = logic.normalize_matches(schedule.get("matches"))
        state["aktualisiert"] = now.isoformat()
        return state


class DbbStatsCoordinator(DataUpdateCoordinator[dict[str, Any]]):
    """Player statistics on their own schedule.

    Primary source: DBB.Scores (NBN23) scoresheet values when an account entry
    exists (refreshed daily, after a new/changed team result and 15 min after
    a game is CLOSED). Fallback: the DBB box scores (v0.3.0 logic, only for
    leagues with statistics): hourly/3-hourly while games are pending,
    otherwise daily and after a new or changed result. Errors never fail this
    coordinator: the last statistics are kept.
    """

    config_entry: ConfigEntry

    def __init__(self, hass: HomeAssistant, entry: ConfigEntry, main: DbbCoordinator) -> None:
        super().__init__(
            hass,
            _LOGGER,
            config_entry=entry,
            name=f"{DOMAIN} {entry.title} statistics",
            update_interval=logic.STATS_INTERVAL_IDLE,
        )
        self.main = main
        self.team_id = main.team_id
        self.player_person_id = main.player_person_id
        self.nbn23_player_fid = main.nbn23_player_fid
        # matchId -> (result string, confirmed, team player lines or None) when fetched
        self._boxscores: dict[int, tuple[str | None, bool, list[dict[str, Any]] | None]] = {}
        self._scorers: dict[str, Any] | None = None
        self._stats_warned = False
        self._nbn23_warned = False
        self._signature: tuple[Any, ...] | None = None

    @property
    def has_player(self) -> bool:
        return self.player_person_id is not None or self.nbn23_player_fid is not None

    @callback
    def async_start(self) -> None:
        """Follow the league coordinator: refresh when the team's results change."""
        self._signature = logic.results_signature(self.main.matches, self.team_id)
        self.config_entry.async_on_unload(self.main.async_add_listener(self._main_updated))

    @callback
    def _main_updated(self) -> None:
        if not self.main.last_update_success:
            return
        signature = logic.results_signature(self.main.matches, self.team_id)
        if signature != self._signature:
            self._signature = signature
            _LOGGER.debug("%s: team results changed, refreshing statistics", self.name)
            self.config_entry.async_create_background_task(
                self.hass, self.async_request_refresh(), f"{self.name} refresh"
            )

    async def _async_update_data(self) -> dict[str, Any]:
        try:
            return await self._async_statistics()
        except Exception as err:  # noqa: BLE001 - statistics must never break the entry
            _LOGGER.warning("%s: statistics update failed, keeping the last values (%s)", self.name, err)
            return self.data or {"statistik": None}

    async def _async_statistics(self) -> dict[str, Any]:
        account = get_account(self.hass)
        if account is not None and self.main.liga_id is not None and self.main.season_team_id:
            try:
                stats = await self._async_nbn23(account)
            except Nbn23AuthError:
                account_auth_failed(self.hass)
            except (Nbn23Error, ValueError, KeyError, TypeError, AttributeError) as err:
                if not self._nbn23_warned:
                    _LOGGER.warning(
                        "%s: DBB.Scores statistics not available, using the DBB data (%s)", self.name, err
                    )
                    self._nbn23_warned = True
            else:
                self._nbn23_warned = False
                self.update_interval = logic.STATS_INTERVAL_IDLE
                return {"statistik": stats}
        if not (self.main.data or {}).get("hat_statistik"):
            return {"statistik": None}
        return await self._async_dbb()

    async def _async_scorers(self) -> None:
        liga_id = self.main.liga_id
        if liga_id is None or not (self.main.data or {}).get("hat_statistik"):
            return
        try:
            body, charset = await self.main.api.scorers_page(liga_id)
            self._scorers = logic.parse_league_scorers(logic.decode_page(body, charset))
        except DbbApiError as err:
            _LOGGER.debug("%s: league scorers page not available: %s", self.name, err)

    async def _async_nbn23(self, account: Nbn23Account) -> dict[str, Any]:
        comp = str(self.main.liga_id)
        team_fid = str(self.main.season_team_id)
        tz = dt_util.now().tzinfo
        schedule = await account.team_schedule(comp, team_fid)
        team = await account.team(comp, team_fid)
        try:
            boxscores: dict[str, Any] | None = await account.team_boxscores(comp, team_fid)
        except Nbn23GraphQLError as err:
            _LOGGER.debug("%s: BoxscoresByTeam not available (%s)", self.name, err)
            boxscores = None
        last_box = None
        latest = nbn23_logic.latest_closed(nbn23_logic.schedule_matches(schedule))
        if latest is not None:
            try:
                box = await account.match_boxscore(str(latest.get("fid")))
                last_box = nbn23_logic.boxscore_players(box, nbn23_logic.is_home(latest, team_fid))
            except Nbn23GraphQLError as err:
                _LOGGER.debug("%s: MatchBoxscore not available (%s)", self.name, err)
        stats = nbn23_logic.build_statistics(
            team, boxscores, schedule, last_box, self.nbn23_player_fid, tz
        )
        if self.nbn23_player_fid is not None:
            info = await account.player_info(comp, team_fid, self.nbn23_player_fid)
            await self._async_scorers()
            summary = nbn23_logic.player_summary(stats, info, self.nbn23_player_fid, self.player_person_id)
            self._add_dbb_values(summary, summary.get("nachname"), summary.get("vorname"))
            summary.pop("vorname", None)
            summary.pop("nachname", None)
            stats["spieler_info"] = summary
        elif self.player_person_id is not None:
            stats["spieler_info"] = {
                "schnitt": None,
                "person_id": self.player_person_id,
                "hinweis": "DBB.Scores-Spieler-ID (nbn23_player_fid) fehlt",
                "quelle": nbn23_logic.SOURCE_NBN23,
            }
        return stats

    def _add_dbb_values(self, summary: dict[str, Any], nachname: str | None, vorname: str | None) -> None:
        """League rank and the DBB statistics page values (official cross-check)."""
        team_name = (self.main.data or {}).get("team")
        rang, anzahl = logic.league_rank(self._scorers, nachname, vorname, team_name)
        row = logic.scorer_row(self._scorers, nachname, vorname, team_name) or {}
        summary.update(
            {
                "liga_rang": rang,
                "liga_anzahl_spieler": anzahl if rang is not None else None,
                "dbb_punkte": row.get("punkte"),
                "dbb_spiele": row.get("spiele"),
                "dbb_schnitt": row.get("schnitt"),
                "dbb_stand": (self._scorers or {}).get("stand"),
            }
        )

    async def _async_dbb(self) -> dict[str, Any]:
        """DBB box scores (v0.3.0 logic)."""
        matches = self.main.matches
        liga_id = self.main.liga_id
        if liga_id is None or not matches:
            return self.data or {"statistik": None}
        games = logic.boxscore_games(matches, self.team_id)
        wanted = {m.match_id for m in games}
        for match_id in list(self._boxscores):
            if match_id not in wanted:
                del self._boxscores[match_id]
        errors: list[str] = []
        for m in games:
            if not logic.boxscore_needs_fetch(m, self._boxscores.get(m.match_id), self.team_id):
                continue
            try:
                data = await self.main.api.boxscore(m.match_id)
            except DbbApiError as err:
                errors.append(str(err))
                continue
            self._boxscores[m.match_id] = (m.result, m.confirmed, logic.team_player_lines(data, self.team_id))
        if errors:
            if not self._stats_warned:
                _LOGGER.warning(
                    "%s: %d box score(s) could not be loaded, keeping the last statistics (%s)",
                    self.name,
                    len(errors),
                    errors[0],
                )
                self._stats_warned = True
        else:
            self._stats_warned = False

        now = dt_util.now()
        entries = [(m, self._boxscores[m.match_id][2]) for m in games if m.match_id in self._boxscores]
        stats = logic.build_statistics(entries, self.team_id, self.player_person_id, now)
        interval = logic.stats_interval(logic.pending_games(entries, self.team_id, now), now)
        if interval != self.update_interval:
            _LOGGER.debug("%s: statistics every %s", self.name, interval)
            self.update_interval = interval

        if self.player_person_id is not None:
            await self._async_scorers()
            team_name = (self.main.data or {}).get("team")
            info = logic.player_summary(stats, self.player_person_id, self._scorers, team_name)
            info["quelle"] = nbn23_logic.SOURCE_DBB
            stats["spieler_info"] = info
        elif self.nbn23_player_fid is not None:
            stats["spieler_info"] = {
                "schnitt": None,
                "person_id": None,
                "hinweis": PLAYER_NOT_FOUND_DBB,
                "quelle": nbn23_logic.SOURCE_DBB,
            }
        return {"statistik": stats}


PLAYER_NOT_FOUND_DBB = "Spieler nicht gefunden (keine DBB-Personen-ID gesetzt)"


class DbbLiveCoordinator(DataUpdateCoordinator[dict[str, Any]]):
    """Live game of the team from DBB.Scores (NBN23).

    Polls only in the live window (kickoff - 15 min until the game is CLOSED,
    at the latest kickoff + 3 h): the match status every 60 s, the match box
    score every 3 min and when the period changes. Outside the window the
    coordinator only wakes up at the next window start (no NBN23 call).
    Errors never make the entities unavailable: state ``kein_spiel`` with
    attribute ``fehler``, or the last values during a game.
    """

    config_entry: ConfigEntry

    def __init__(self, hass: HomeAssistant, entry: ConfigEntry, main: DbbCoordinator) -> None:
        super().__init__(
            hass,
            _LOGGER,
            config_entry=entry,
            name=f"{DOMAIN} {entry.title} live",
            update_interval=nbn23_logic.IDLE_MAX,
        )
        self.main = main
        self.player_fid = main.nbn23_player_fid
        self._done: dict[int, datetime] = {}  # match id -> time it was seen CLOSED
        self._finished: tuple[datetime, dict[str, Any]] | None = None  # ("beendet" until, data)
        self._game: int | None = None
        self._sched_entry: dict[str, Any] | None = None
        self._own_players: list[dict[str, Any]] | None = None
        self._last_box_at: datetime | None = None
        self._last_period: Any = None
        self._status_query_ok = True
        self._seen_status: set[str] = set()
        self._warned = False
        self._unsub_stats: Callable[[], None] | None = None

    @callback
    def async_shutdown_timers(self) -> None:
        if self._unsub_stats is not None:
            self._unsub_stats()
            self._unsub_stats = None

    def _kickoffs(self, now: datetime) -> list[tuple[int, datetime]]:
        tz = now.tzinfo
        assert tz is not None
        out = []
        for m in logic.team_games(self.main.matches, self.main.team_id):
            if m.cancelled or m.day is None or m.kickoff is None:
                continue
            kickoff = datetime.combine(m.day, m.kickoff, tzinfo=tz)
            out.append((m.match_id, kickoff))
        return out

    @staticmethod
    def _idle(fehler: str | None = None) -> dict[str, Any]:
        return {"state": nbn23_logic.STATE_NONE, "fehler": fehler, "aktualisiert": dt_util.now().isoformat()}

    async def _async_update_data(self) -> dict[str, Any]:
        try:
            return await self._async_live()
        except Exception as err:  # noqa: BLE001 - the live sensors must never break the entry
            _LOGGER.warning("%s: live update failed (%s)", self.name, err)
            self.update_interval = nbn23_logic.LIVE_POLL
            return self._idle(str(err))

    async def _async_live(self) -> dict[str, Any]:
        now = dt_util.now()
        for match_id, at in list(self._done.items()):
            if now - at > nbn23_logic.LIVE_MAX + nbn23_logic.FINISHED_SHOWN:
                del self._done[match_id]
        kickoffs = self._kickoffs(now)
        done = set(self._done)
        finished_until = None
        finished_data = None
        if self._finished is not None:
            finished_until, finished_data = self._finished
            if finished_until <= now:
                self._finished = None
                finished_until = finished_data = None

        game = nbn23_logic.live_window_game(kickoffs, now, done)
        account = get_account(self.hass)
        if game is None or account is None or not self.main.season_team_id or self.main.liga_id is None:
            self._reset_game()
            self.update_interval = nbn23_logic.next_live_interval(kickoffs, now, False, finished_until, done)
            if finished_data is not None:
                return finished_data
            fehler = None
            if account is None:
                fehler = "Kein DBB.Scores-Konto eingerichtet" if self.hass.data.get(DATA_ACCOUNT) is None else "DBB.Scores-Anmeldung abgelaufen"
            return self._idle(fehler)

        match_id, kickoff = game
        try:
            data = await self._async_poll(account, match_id, kickoff, now)
        except Nbn23AuthError:
            account_auth_failed(self.hass)
            self._reset_game()
            self.update_interval = nbn23_logic.LIVE_POLL
            return self._idle("DBB.Scores-Anmeldung abgelaufen")
        except Nbn23Error as err:
            if not self._warned:
                _LOGGER.warning("%s: DBB.Scores live data not available (%s)", self.name, err)
                self._warned = True
            self.update_interval = nbn23_logic.LIVE_POLL
            if self.data and self.data.get("spiel_id") == str(match_id):
                return {**self.data, "fehler": str(err), "aktualisiert": now.isoformat()}
            return self._idle(str(err))
        self._warned = False
        return data

    def _reset_game(self) -> None:
        self._game = None
        self._sched_entry = None
        self._own_players = None
        self._last_box_at = None
        self._last_period = None

    async def _async_poll(
        self, account: Nbn23Account, match_id: int, kickoff: datetime, now: datetime
    ) -> dict[str, Any]:
        comp = str(self.main.liga_id)
        team_fid = str(self.main.season_team_id)
        match_fid = str(match_id)
        if self._game != match_id:
            self._reset_game()
            self._game = match_id
        status_entry = None
        if self._sched_entry is None:
            schedule = await account.team_schedule(comp, team_fid)
            self._sched_entry = nbn23_logic.match_status_entry(schedule, match_fid)
            if self._sched_entry is None:
                raise Nbn23Error(f"match {match_fid} not in the DBB.Scores schedule")
            status_entry = self._sched_entry
        if status_entry is None and self._status_query_ok:
            try:
                status_entry = nbn23_logic.match_status_entry(await account.matches_status(match_fid), match_fid)
            except Nbn23GraphQLError as err:
                _LOGGER.info("%s: MatchesStatus not usable (%s), polling the team schedule instead", self.name, err)
                self._status_query_ok = False
        if status_entry is None:
            schedule = await account.team_schedule(comp, team_fid)
            status_entry = nbn23_logic.match_status_entry(schedule, match_fid)
            if status_entry is None:
                raise Nbn23Error(f"match {match_fid} not in the DBB.Scores schedule")
            self._sched_entry = status_entry

        raw = nbn23_logic.status_of(status_entry)
        if raw is not None and raw not in self._seen_status:
            self._seen_status.add(raw)
            _LOGGER.info("%s: DBB.Scores match status %r (match %s)", self.name, raw, match_fid)
        state = nbn23_logic.live_state(raw, None, now)
        period = (status_entry.get("timeStatus") or {}).get("period")
        if state in (nbn23_logic.STATE_RUNNING, nbn23_logic.STATE_FINISHED) and (
            self._last_box_at is None
            or period != self._last_period
            or now - self._last_box_at >= nbn23_logic.BOXSCORE_POLL
        ):
            self._last_box_at = now
            self._last_period = period
            try:
                box = await account.match_boxscore(match_fid)
                players = nbn23_logic.boxscore_players(box, nbn23_logic.is_home(self._sched_entry, team_fid))
                if players:  # empty/restricted answer: keep the last values
                    self._own_players = players
            except Nbn23GraphQLError as err:
                _LOGGER.debug("%s: MatchBoxscore not available (%s)", self.name, err)

        attrs = nbn23_logic.live_attributes(
            status_entry, self._sched_entry, team_fid, self._own_players, self.player_fid
        )
        previous = self.data or {}
        if attrs["punkte_heim"] is None and previous.get("spiel_id") == match_fid:
            for key in ("spielstand", "punkte_heim", "punkte_gast", "viertel_ergebnisse"):
                attrs[key] = previous.get(key)
        data = {
            "state": state,
            **attrs,
            "spiel_id": match_fid,
            "anpfiff": kickoff.isoformat(),
            "aktualisiert": now.isoformat(),
            "fehler": None,
        }
        if nbn23_logic.is_finished_status(raw):
            self._done[match_id] = now
            until = now + nbn23_logic.FINISHED_SHOWN
            self._finished = (until, data)
            self._schedule_stats_refresh()
            self._reset_game()
            self.update_interval = nbn23_logic.next_live_interval(
                self._kickoffs(now), now, False, until, set(self._done)
            )
        else:
            self.update_interval = nbn23_logic.LIVE_POLL
        return data

    def _schedule_stats_refresh(self) -> None:
        stats = self.main.stats
        if stats is None:
            return
        self.async_shutdown_timers()

        @callback
        def _refresh(_now: datetime) -> None:
            self._unsub_stats = None
            self.config_entry.async_create_background_task(
                self.hass, stats.async_request_refresh(), f"{self.name} statistics after game"
            )

        self._unsub_stats = async_call_later(
            self.hass, nbn23_logic.STATS_AFTER_CLOSED.total_seconds(), _refresh
        )
