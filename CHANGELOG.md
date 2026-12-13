# Changelog

## [0.4.6] - 2026-12-13 – DBB.Scores: own SSL context for the GraphQL calls (fixes the HTML 502)

### Fixed

- DBB.Scores (NBN23) GraphQL calls from Home Assistant answered HTML 502: the NBN23 gateway rejects the TLS ClientHello of Python's default SSL context on OpenSSL 3 (Python 3.13 + OpenSSL 3.5, as in HA; reproduced by the user on a Mac). The GraphQL calls (incl. `CreateUser`) now use their own SSL context: `ssl.create_default_context()` with `set_ciphers("DEFAULT")` (TLS 1.3 kept, certificate and host name checks unchanged), built once in the executor when the account entry is set up and passed per request. Home Assistant's shared SSL context is never changed; the Firebase sign-in/refresh calls keep it. No ALPN is offered.
- Fallback: if a GraphQL call still answers HTML 502 with that context, it is retried once with a second context that additionally caps at TLS 1.2; the context that answers is kept for later calls and named once at INFO ("DBB.Scores GraphQL calls use the SSL context: …"). If both answer 502, the first context is used again on the next try (backoff as before); the failure WARNING names the SSL context, so the log shows the status line of both contexts.
- The device registration (`CreateUser`, `x-set-device-id: true`) is only triggered by 403 `user-concurrency` (unchanged since v0.4.4), never by a 502.

### Removed

- The temporary service `dbb_basketball.nbn23_diagnose` from v0.4.5 and its run 30 s after the account entry is set up (with `services.yaml`, `icons.json` and the service strings).

### Added

- Tests: the GraphQL SSL contexts set the cipher list `DEFAULT` (and TLS 1.2 max for the fallback); HTML 502 with the first context → one retry with the TLS 1.2 context, which is then kept; the first context is kept when it works; 502 with both contexts → one WARNING per context, back to the first context, no `CreateUser`, backoff.

### Dashboard notes

- No entity changes.
- Removed service `dbb_basketball.nbn23_diagnose` (temporary, was never meant for dashboards; nothing replaces it).
- Once DBB.Scores answers: `sensor.slama_jama_u12_spieler_schnitt` and `sensor.slama_jama_u12_spielerstatistik` switch to attribute `quelle` "DBB.Scores (Spielbericht)", and `sensor.slama_jama_u10_spieler_schnitt` / `sensor.slama_jama_u10_spielerstatistik` get values (U10 statistics only come from DBB.Scores).

## [0.4.5] - 2026-12-13 – DBB.Scores: temporary diagnostics service for the 502

### Added

- Temporary service `dbb_basketball.nbn23_diagnose` (no fields; also runs once 30 s after the DBB.Scores account entry is set up). It sends the same GraphQL request to `https://internal.nbn23.app/graphql` in seven variants and logs one WARNING per variant with only the variant name, the HTTP status and the first 60 characters of the body:
  - A: no token, app headers, `{__typename}`, integration session; B: same through a plain `aiohttp.ClientSession()`; C: same through the integration session with `ssl=ssl.create_default_context()`.
  - D: ID token + `teamSchedule` (U12 team), integration session; E: same through the plain session; F: like E with `data=json.dumps(body)`; G: like E plus `x-set-device-id: true`.
  - One more WARNING with the User-Agent actually sent (uid replaced by `<uid>`) and the Accept-Encoding value, per session. Never logs tokens, the device id or the uid. The diagnostics do not change the backoff or registration state.
- Tests: uid redaction; the diagnostics against a local test server (7 variants, no secrets in the log).

### Dashboard notes

- No entity changes.
- New service `dbb_basketball.nbn23_diagnose` (temporary, for troubleshooting only; not for dashboards).

## [0.4.4] - 2026-12-13 – DBB.Scores: own HTTP session so the app's User-Agent goes on the wire

### Fixed

- DBB.Scores (NBN23) calls answered HTML 502: the backend answers every request without the app's `User-Agent` (`com.nbn23.germanapp/…`) with that 502 (isolation tests from the chat, 2026-12-13). The account now uses its **own aiohttp session** (no default headers, HA's preloaded SSL context) instead of Home Assistant's shared session, which identifies as Home Assistant; the per-request app headers are exactly what is sent. The session is closed when the account entry unloads or HA stops.
- A 502 no longer triggers the device registration (`CreateUser`); only 403 `user-concurrency` does. The registration right after setup stays as in v0.4.3. A 502 still forces one token refresh and one retry.

### Added

- DEBUG trace of every GraphQL request (`aiohttp` `TraceConfig`, `on_request_headers_sent`): the names of the headers that went on the wire and whether `User-Agent` starts with `com.nbn23.germanapp/` – never header values (Authorization, x-device-id, uid). If a request goes out without the app's User-Agent, one WARNING says so.
- Tests: header-name check helper; a GraphQL call through the integration's own session against a local test server carries the app's User-Agent and x-device-id on the wire (runs in CI, Python 3.11+); `tests_ha` route the own session through the aiohttp mock. CI installs `aiohttp` for the unit tests.

### Dashboard notes

- No entity changes.
- With DBB.Scores working: `sensor.slama_jama_u12_spieler_schnitt` attribute `quelle` "DBB.Scores (Spielbericht)" (13.0); `sensor.slama_jama_u10_spieler_schnitt` / `sensor.slama_jama_u10_spielerstatistik` get values (26.3).

## [0.4.3] - 2026-12-13 – DBB.Scores: the app's exact request headers and device registration

### Fixed

- DBB.Scores (NBN23) requests now send exactly the header set of the DBB.Scores app (from the app's captured requests): `x-package-name`, `Accept: */*`, `x-user-premium: false`, `Authorization: Bearer <ID token>`, `Accept-Encoding: gzip, deflate, br` (without `br` if HA cannot decode Brotli), `Accept-Language: en-US,en;q=0.9`, `Content-Type`, `User-Agent: com.nbn23.germanapp/2.17.0 (uid=…)`, `x-device-id`, `Connection: keep-alive`, `x-package-version: 2.17.0`, in the app's order.
- `x-device-id` is an UPPERCASE UUID like the app's; it is generated once per account entry and stored (an existing lowercase id is converted to uppercase once on setup, so it stays the same device).
- Device registration like the app on a new device: right after the account entry is set up, and whenever a call answers HTTP 502 or 403 `user-concurrency`, the integration sends the app's `CreateUser` (`upsertUser`) with `x-set-device-id: true` (no `x-user-premium`) and the app's variables (`provider` CUSTOM, `appVersion` 2.17.0, `language` EN, `platform` IOS, `platformVersion` 27.2, consent flags as the app), then retries the call once. Name, e-mail and `emailVerified` come from the account (Firebase `accounts:lookup`; e-mail from the entry; name falls back to the part of the e-mail before "@"); they are never logged. Log: INFO "device registered (upsertUser: true)" or WARNING "device registration not confirmed: HTTP …".
- After setup the team entries refresh their statistics and live game once the registration is done (before, they could be skipped during HA startup).

### Added

- Unit tests for the header set and order, the registration headers and variables, and the 502/403 registration trigger.

### Dashboard notes

- No entity changes.
- With a working DBB.Scores account: `sensor.slama_jama_u12_spieler_schnitt` attribute `quelle` "DBB.Scores (Spielbericht)"; `sensor.slama_jama_u10_spieler_schnitt` / `sensor.slama_jama_u10_spielerstatistik` exist (created only with DBB.Scores data).

## [0.4.2] - 2026-12-13 – DBB.Scores errors visible, token refresh and retry, backoff; live window 60 min before / 90 min after

### Fixed

- DBB.Scores (NBN23) answers that are not JSON (e.g. the HTML "502 Bad Gateway" page) no longer show up only as `JSONDecodeError`: the body is read as text first, then parsed. On a non-JSON answer or HTTP status ≥ 400 the integration logs once per kind (operation, status, content type) at WARNING: HTTP status, content type, the first 200 characters of the body, the operation and the seconds until the ID token expires (from its `exp` claim). The token itself is never logged. Error texts now read e.g. `teamSchedule: HTTP 502 text/html (not JSON)`.
- On HTTP 401 **or 502** the ID token is refreshed (forced) and the request is retried once.

### Changed

- Auth chain checked: the `Authorization: Bearer` value is the Firebase ID token from the `securetoken` refresh (never the refresh token); after a restart the stored refresh token is exchanged first. The ID token is now refreshed 5 min before it expires (was 2 min), using the earlier of `expires_in` and the JWT `exp` claim. The device registration (`CreateUser` with `x-set-device-id: true`) is only sent on a 403 `user-concurrency` answer, now at most once per HA start.
- Backoff after 5xx / network errors: no DBB.Scores request for 1, 5, 15 min, then hourly, until a request succeeds again (log "DBB.Scores reachable again"). Statistics keep the DBB fallback meanwhile and retry when the backoff ends; live polling waits for the backoff too.
- Live window: `vor_spiel` and polling start **60 min** before kickoff (was 15 min); before the game `Match` is polled every 10 min, from kickoff − 5 min every 60 s. `beendet` is shown for **90 min** after the end (first `FINISHED`/`CLOSED` seen; was 2 h after the last poll), then `kein_spiel`.

### Added

- `live_spiel` attributes `anpfiff` (ISO kickoff time, while a game is in the window), `sekunden_bis_anpfiff` (seconds until kickoff at the last poll, only while `vor_spiel`), `beendet_um` (ISO end time) and `ausblenden_um` (end + 90 min).
- Unit tests for the new windows/intervals, JWT expiry, body excerpt and backoff steps.

### Dashboard notes

- `sensor.slama_jama_u12_live_spiel` / `sensor.slama_jama_u10_live_spiel`: new attributes `sekunden_bis_anpfiff` (int or null; not recorded), `beendet_um` and `ausblenden_um` (ISO datetime or null); `anpfiff` (ISO datetime) is set from 60 min before kickoff.
- Changed timing: `vor_spiel` from kickoff − 60 min (was − 15 min); `beendet` until 90 min after the end (was 2 h). States unchanged: `kein_spiel` / `vor_spiel` / `laeuft` / `beendet`.
- With a working DBB.Scores account: `sensor.slama_jama_u12_spieler_schnitt` attribute `quelle` "DBB.Scores (Spielbericht)"; `sensor.slama_jama_u10_spieler_schnitt` / `sensor.slama_jama_u10_spielerstatistik` exist (created only with DBB.Scores data).

## [0.4.1] - 2026-12-13 – Live game with the app's real Match/MatchBoxscore queries

### Changed

- Live game: the status now comes from the app's real `Match` query (recorded during a live game on 2026-12-13), polled every 60 s like the app; the unverified `MatchesStatus` query and the `teamSchedule` fallback for live are gone. `MatchBoxscore` (whole game, `periods: []`) is also read every 60 s, but only parsed again when the completed periods, the status or the total score changed.
- `MatchBoxscore` uses the app's real query (with `$periods` and the full stats incl. `fouls`); the statistics of the latest game use it too.
- Statistics refresh right after a game: when the team's match turns `FINISHED` (final whistle) and once more at `CLOSED` (was: only 15 min after CLOSED). After `CLOSED` the match is not polled any more; `beendet` stays for 2 h.

### Added

- `live_spiel` attributes `restzeit` (game clock "M:SS" from `timeStatus.time`), `viertel_text` ("Viertel 4 · 0:48" while running, "Ende" after the game), `abgeschlossene_viertel`, `stand_nach_viertel` (the period the score belongs to: with a free account score and box score update only at the end of each period).
- `spieler_fouls` now has a value: the configured player's fouls from the box score.
- Unit tests on the recorded live game (LIVE / FINISHED / CLOSED, whole game and per-period box score, change detection, statistics trigger).

### Fixed

- The v0.4.0 note "the app's `MatchBoxscore` query has only points (no fouls)" was wrong: the recorded query has `fouls` for every player.

### Dashboard notes

- `sensor.slama_jama_u12_live_spiel` / `sensor.slama_jama_u10_live_spiel`: new attributes `restzeit` ("M:SS" or null), `viertel_text` (e.g. "Viertel 4 · 0:48" while `laeuft`, "Ende" when `beendet`, null before the game), `abgeschlossene_viertel` (int), `stand_nach_viertel` (int or null; the score `spielstand` refers to the end of this period, e.g. 3 while period 4 is running).
- Changed: `viertel_ergebnisse` is now a list of `{viertel, eigene, gegner}` (own score first; was `{viertel, heim, gast}`). `spieler_fouls` now has a value (was always null). `status_roh` values seen: `NOT_STARTED`, `LIVE`, `FINISHED`, `CLOSED`. `beendet` now starts at `FINISHED` (final whistle, final score), about 2 min before `CLOSED`.
- Unchanged: states `kein_spiel` / `vor_spiel` / `laeuft` / `beendet`, the other attributes, `binary_sensor.slama_jama_u12_spiel_laeuft` / `binary_sensor.slama_jama_u10_spiel_laeuft`. Without an account still `kein_spiel` with `fehler`.

## [0.4.0] - 2026-12-13 – DBB.Scores scoresheet statistics and live game

### Added

- Optional **DBB.Scores account** (new config entry type, single instance): Add Integration -> DBB Basketball -> "DBB.Scores-Konto" with "Anmelden" (API key, e-mail, password; only the refresh token is stored) and "Passwort per E-Mail festlegen" (password-reset mail). Reauth flow plus a notification "DBB.Scores-Anmeldung abgelaufen" when the sign-in is rejected. Unofficial use of the DBB.Scores (NBN23) backend, free account only: no premium endpoints, `x-user-premium: false`, no photos.
- Scoresheet player statistics from DBB.Scores as the primary source (`getTeam`, `BoxscoresByTeam`, `GetPlayerInfo`, `MatchBoxscore` of the latest CLOSED game), also for leagues without DBB statistics (U10). Anonymous players stay one combined "Anonyme Spieler" row. Refreshed daily, after a new/changed team result and 15 min after each game of the team is CLOSED.
- Live game per team: `sensor.<entry>_live_spiel` and `binary_sensor.<entry>_spiel_laeuft`. Polling only from kickoff - 15 min until the game is CLOSED (max kickoff + 3 h): match status every 60 s, match box score every 3 min and on a period change. Each new raw status is logged once at INFO.
- Option `nbn23_player_fid` (DBB.Scores player ID) per team entry.

### Changed

- `quelle` of the statistics is now "DBB.Scores (Spielbericht)" or, for the DBB fallback (no account, sign-in expired, DBB.Scores errors), "DBB (offiziell)" (was "basketball-bund.net Boxscores"). Without an account everything else works as in 0.3.0.
- The config flow starts with a menu: "Mannschaft hinzufügen" | "DBB.Scores-Konto".

### Dashboard notes

- New entities (every team entry): `sensor.slama_jama_u12_live_spiel`, `binary_sensor.slama_jama_u12_spiel_laeuft`, `sensor.slama_jama_u10_live_spiel`, `binary_sensor.slama_jama_u10_spiel_laeuft`. `live_spiel` state: `kein_spiel` | `vor_spiel` | `laeuft` | `beendet` (enum); attributes `gegner`, `heimspiel`, `spielstand` (own score first), `heim`, `gast`, `punkte_heim`, `punkte_gast`, `viertel`, `periodenzahl` (8 for U12/U10), `zeit`, `viertel_ergebnisse` (list of `{viertel, heim, gast}`), `spieler_punkte`, `spieler_fouls` (always null for now: the app's box score query has no fouls), `status_roh`, `anpfiff`, `spiel_id`, `fehler`, `aktualisiert`. `spiel_laeuft` is on while `live_spiel` is `laeuft` (attributes `spielstand`, `viertel`, `fehler`). Without an account: `kein_spiel` / off with `fehler` "Kein DBB.Scores-Konto eingerichtet".
- New for U10 **only once a DBB.Scores account exists and `nbn23_player_fid` is set**: `sensor.slama_jama_u10_spielerstatistik` and `sensor.slama_jama_u10_spieler_schnitt` (same attributes as U12).
- `sensor.slama_jama_u12_spielerstatistik` / `sensor.slama_jama_u10_spielerstatistik`: changed values of `quelle` ("DBB.Scores (Spielbericht)" | "DBB (offiziell)"). With DBB.Scores: `spieler` rows have `person_id` null and `player_id` = DBB.Scores fid; `nummer` only from the latest game's box score (else null); `ausstehend` 0, `ausstehend_spiele` []; state = number of CLOSED games of the team (forfeits included).
- `sensor.slama_jama_u12_spieler_schnitt` / `sensor.slama_jama_u10_spieler_schnitt`: new attribute `quelle` (same values). With DBB.Scores the values are scoresheet values (U12 Paul 13.0 on 2026-12-13 instead of the official 10.0; U10 26.3); `statistik_ausstehend` []; `dbb_*` and `liga_rang` still from the DBB page (U12 only).

## [0.3.0] - 2026-12-13 – Pending box scores, own statistics schedule

### Fixed

- Empty box score templates no longer count: a box score is complete when the team's player points add up to the team's own score (forfeits count as they are). An incomplete box score of a game that started less than 14 days ago is "ausstehend" (pending) and not counted at all (no game, no points); after 14 days it counts as it is, matching the DBB statistics page. Example 2026-12-13: today's empty template made Paul 40 points in 5 games (8.0); now 40 in 4 games (10.0) until the real numbers arrive.
- Changed results are re-read: a box score is fetched again when the match's result or confirmation changed (e.g. matchday 7, 57:58 → 0:20 forfeit) or while it is incomplete. Only complete box scores with unchanged match data are skipped.

### Changed

- Player statistics have their own refresh schedule, independent of the league data: hourly while a pending game started less than 48 h ago, every 3 h while any game is pending, otherwise every 24 h plus an immediate refresh when the league refresh sees a new or changed result of the team. Statistics errors keep the last statistics and never affect the other sensors. Each statistics refresh also reads the DBB scorers page.

### Added

- `spieler_schnitt` attributes `letztes_spiel_status`, `statistik_ausstehend`, `dbb_punkte`, `dbb_spiele`, `dbb_schnitt`, `dbb_stand`; `spielerstatistik` attributes `ausstehend`, `ausstehend_spiele`.

### Dashboard notes

- No new, renamed or removed entities. The 8 league sensors are unchanged.
- `sensor.slama_jama_u12_spielerstatistik`: new attributes `ausstehend` (number of pending games, int) and `ausstehend_spiele` (list of `{datum: "YYYY-MM-DD", gegner, ergebnis: own score first}`). State = number of **counted** games (pending games excluded); `stand` = date of the newest counted game.
- `sensor.slama_jama_u12_spieler_schnitt`: new attributes `letztes_spiel_status` ("erfasst" | "ausstehend" | "nicht gespielt"), `statistik_ausstehend` (same list as `ausstehend_spiele`), `dbb_punkte`, `dbb_spiele`, `dbb_schnitt`, `dbb_stand` (the DBB scorers page's values for the player and the page's "Stand" date; null if not found). Changed meaning: `letztes_spiel_punkte` / `letztes_spiel_datum` refer to the latest game with counted statistics while a newer one is pending; state, `punkte` and `spiele` exclude pending games.

## [0.2.1] - 2026-12-13 – Real jersey numbers

### Fixed

- Jersey number (`nummer`) of a player: the DBB box scores often carry "0" as a placeholder. The number is now the most frequent non-zero number over all of the player's box scores (on a tie the one from the most recent game); "0" only if the player never had another number. Before, it was the number of the most recent game, so most players showed "0".

### Dashboard notes

- No new, renamed or removed entities.
- Changed value: `nummer` in the `spieler` list of `sensor.slama_jama_u12_spielerstatistik` and the `nummer` attribute of `sensor.slama_jama_u12_spieler_schnitt` now show the real jersey number (e.g. Paul "15") instead of "0". "Anonyme Spieler" keeps `nummer` null.

## [0.2.0] - 2026-12-13 – Player statistics

### Added

- Player statistics from the DBB box scores for leagues with statistics (`statisticType` ≠ 0): new sensor `spielerstatistik` with all players of the team (points, games, average, threes, free throws, fouls, team rank). Anonymous players (no publication consent) are summed up in one row "Anonyme Spieler" and never identified. Verified against the DBB scorers page of league 53840.
- Options flow (Configure): optional `player_person_id` (DBB person ID from the box score). When set, new sensor `spieler_schnitt` with the player's points per game, team rank and league rank (from the DBB scorers page). Saving the option reloads the entry.
- Box scores of confirmed results are cached; unconfirmed games are re-read on each refresh. Box score or scorers page errors keep the last statistics and never make the other sensors unavailable.

### Dashboard notes

New entities (U12 entry "Slama Jama U12"; the U10 league has no statistics, so U10 gets no new entities):

- `sensor.slama_jama_u12_spielerstatistik` – state: number of games with a box score (6 on 2026-12-13). Attributes: `spieler` (list, sorted by points: `platz`, `name`, `nummer`, `person_id`, `spiele`, `punkte`, `schnitt`, `dreier`, `freiwuerfe` "made/attempted", `fouls`, `ist_spieler`; the row "Anonyme Spieler" is always last with `platz`/`person_id`/`nummer` null; not recorded), `stand` (date of the newest game counted), `quelle`.
- `sensor.slama_jama_u12_spieler_schnitt` – only when `player_person_id` is set (1090674 = Paul). State: points per game (unit `Pkt./Spiel`, 1 decimal, state_class measurement; 10.0 on 2026-12-13). Attributes: `name`, `person_id`, `player_id`, `nummer`, `punkte`, `spiele`, `dreier`, `freiwuerfe`, `fouls`, `team_rang`, `liga_rang`, `liga_anzahl_spieler`, `letztes_spiel_punkte` (null if he did not play), `letztes_spiel_datum`. If the player is in no box score: state unknown and only `person_id` + `hinweis` "Spieler nicht gefunden".
- Note: the DBB box scores mostly carry jersey number "0", so `nummer` is often "0".
- The 8 existing sensors are unchanged.

## [0.1.0] - 2026-12-12 – First release

### Added

- Config flow: one entry per team, identified by the permanent DBB team ID (`teamPermanentId`); the title defaults to team name + age group.
- League resolved from the team on every refresh (newest season, league with most games).
- Sensors per team: `tabellenplatz`, `letztes_spiel`, `naechstes_spiel`, `spieltag` (see README).
- Official DBB table where published; otherwise a computed table with the DBB rules (`tabelle_offiziell: false`), verified against the official U12 table of league 53840.
- Adaptive polling: 1 h while results are pending, 2 h on weekends, 6 h otherwise.
- Large list attributes (`tabelle`, `spiele`, `vorherige_spiele`, `naechste_spiele`, `spielfrei`, `naechste_spielfrei`) are excluded from the recorder.

### Dashboard notes

New entities (with the default titles of Paul's two teams):

- U12 (team ID 313156, title `Slama Jama Gröbenzell U12`): `sensor.slama_jama_grobenzell_u12_tabellenplatz`, `sensor.slama_jama_grobenzell_u12_letztes_spiel`, `sensor.slama_jama_grobenzell_u12_naechstes_spiel`, `sensor.slama_jama_grobenzell_u12_spieltag`
- U10 (team ID 165476, title `Slama Jama Gröbenzell U10`): same four keys with prefix `sensor.slama_jama_grobenzell_u10_`
- Attributes as listed in README "Entities". The U10 table is computed (`tabelle_offiziell: false`), so show it as "inoffiziell".
