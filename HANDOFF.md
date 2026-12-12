# Handoff

Shared between Claude Code (code changes and releases) and Claude Cowork (installs updates, maintains dashboards).

## Last release

- Integration: DBB Basketball (`dbb_basketball`)
- Version: v0.2.1
- Released: 2026-12-13
- Changes and entity changes: `CHANGELOG.md` → `## [0.2.1]` → "Dashboard notes"
- Home Assistant update entity: `update.dbb_basketball`
- Tests: 32 unit tests (`tests/`) green (3 new for the jersey number rule). Only `logic.py` changed, so `tests_ha/` was not re-run.
- Installed in HA (2026-12-13 00:25): OK – installed_version v0.2.1 via Marketplace, one restart (00:23, HA back 00:24:35, sensors updated 00:24:48). Release and Validate workflows green (Release run https://github.com/BigBasti84/ha_dbb_basketball/actions/runs/49039676628). `sensor.slama_jama_u12_spieler_schnitt` = 10.0, attribute `nummer` = "15" (was "0"); `sensor.slama_jama_u12_spielerstatistik` = 6 (stand 2026-12-06), `nummer` per player: Stawinski 12, Kleber 14, Leinmüller 15, Bilibau 4, Leberle 9, Pianykh 5, Terán-Tambaco 7, Truxa 15, Berger 13, Keller 6, "Anonyme Spieler" None – no named player with "0". All other values unchanged (points, games, average, threes, free throws, fouls, ranks, liga_rang 13 of 95, letztes_spiel_punkte 17; U12 5 / 86:14 / 2026-12-13 09:00 / 9; U10 4 / 40:64 / 2027-01-31 / 7). No system log entries from dbb_basketball. Paul's display reloaded via `input_button.display_neu_laden_paul` (00:25:31).

## Code requests

<!--
Process:
1. Claude chat writes a request here when a change needs integration code
   (one numbered entry: date, what, why, acceptance criteria). If the change
   is for a dashboard, add a "Dashboard:" line with the dashboard (url_path),
   the view, and the card to add or change (card type, entities, position).
2. A file trigger on the Mac starts Claude Code about one minute after this
   file changes (plus an hourly check) and picks up open requests.
3. Claude Code implements, releases (CLAUDE.md procedure, CHANGELOG with
   "Dashboard notes"), updates "Last release", and moves the request to
   "Done" with the version.
4. The same Claude Code run installs the release via HACS, restarts HA,
   verifies the Dashboard notes entities and applies each request's
   "Dashboard:" change. Claude chat only steps in for problems or
   dashboard work without a code change.
-->

_No open requests._

## Dashboard requests

<!--
Cowork: add a request here only when a dashboard needs something the integration
does not provide (new entity, attribute or service). One bullet per request, with
the date and what the card needs.
Claude Code: when a release delivers a request, move it to "Done" with the version.
-->

_No open requests._

## Done

1. **2026-12-12: First release v0.1.0, install via HACS, set up Paul's two teams** — Done in v0.1.0. Released 2026-12-12 (after fixing repo description/topics); HACS install and the two config entries done (entries added by the user, HACS switched to v0.1.0 from the chat); result under "Last release".
   - What: The code for v0.1.0 was written and tested in the chat (18 unit tests in `tests/`, 3 HA-core tests in `tests_ha/`, live check against basketball-bund.net on 2026-12-12). No code changes needed.
     1. Check: `python -m pytest tests -q` green; manifest version 0.1.0; CHANGELOG `## [0.1.0]` has `### Dashboard notes`.
     2. Release v0.1.0 per CLAUDE.md (tag `v0.1.0`), Release workflow green.
     3. In HA: add custom repository `BigBasti84/ha_dbb_basketball` (type Integration) in HACS, install v0.1.0, restart HA once.
     4. Add two config entries of `dbb_basketball`: team ID `313156`, name left empty (title becomes `Slama Jama Gröbenzell U12`), and team ID `165476` (title `Slama Jama Gröbenzell U10`).
   - Why: Paul's basketball results and standings (U10 + U12) for the kids dashboard; data source evaluation in project doc `dbb-basketball-datenquelle.md`.
   - Done when: v0.1.0 released; installed via HACS; "Last release" says "Installed in HA (...): OK"; the 8 entities from the CHANGELOG Dashboard notes exist and are not unavailable; `sensor.slama_jama_grobenzell_u12_tabellenplatz` has `tabelle_offiziell: true` and 8 table rows, `sensor.slama_jama_grobenzell_u10_tabellenplatz` has `tabelle_offiziell: false` and 7 rows; no `dbb_basketball` errors in the system log. If adding the config entries is not possible from Claude Code, write "Blocked" with the reason (the chat adds them).
   Blocked (2026-12-12): tag `v0.1.0` is pushed, but the Release workflow failed in HACS validation because the GitHub repo has no description and no topics (details and run URL under "Last release"). Please set the description and topics in the GitHub repo settings and re-run the Release workflow for tag `v0.1.0` (or tell Claude Code to do it), then remove this Blocked line so the next run installs it and adds the config entries.

2. **2026-12-12: U12 player statistics (team table + configurable player with points per game) – release v0.2.0** — Done in v0.2.0 (2026-12-13).
   - What: New player statistics for teams whose league has statistics (U12 league 53840 has `statisticType` 1; the U10 league 53867 has `statisticType` 0 and no player data, so U10 gets no statistics entities or shows none).
     1. **Data source: REST box scores** (JSON, public): `GET https://www.basketball-bund.net/rest/match/id/{matchId}/boxscore` → `data.matchBoxscore.homePlayerStats` / `guestPlayerStats` (pick the side whose team has the entry's `teamPermanentId`). Per player: `pts`, `onePoints.made/attempted` (free throws), `twoPoints.made`, `threePoints.made`, `fouls`, `player.playerId`, `player.no`, `player.person.id`, `player.person.vorname/nachname`, `player.anonym`. Anonymous players (no publication consent) come with `playerId` 0, `person.id` 0 and names `***`/`****`: never try to identify them, sum them into one row "Anonyme Spieler" (no per-player split possible). `data.matchInfo` is available via `/rest/match/id/{matchId}/matchInfo` but is not needed.
        Verified 2026-12-12 against `https://www.basketball-bund.net/statistik.do?reqCode=statBesteWerfer&liga_id=53840&_top=-1`: summing the box scores of all Gröbenzell 2 games gives exactly the page's points/games per named player (Stawinski Lukas 57/5, Kleber Benedikt 49/5, Leinmüller Paul 40/4, Bilibau Dragos Mihail 17/5, Leberle Paul 12/3, Pianykh Anastasiia 10/4, Terán-Tambaco Emmanuel 9/4). "Games" = number of box scores the player appears in.
        Fetch box scores only for the team's games with a result; cache by matchId in the coordinator; re-fetch a cached game only while its result is not confirmed (`ergebnisbestaetigt` false), at most once per refresh. Skip a game without `matchBoxscore` (e.g. statistics not entered yet) and keep going. Network errors on box scores must not make the main sensors unavailable (keep the last statistics, log a warning once).
     2. **League rank (optional extra)**: one request to the statistics page above per refresh (HTML, encoding latin-1, rows: Rang, Nachname, Vorname, Mannschaft, Punkte, Spiele, Schnitt, header "Stand: DD.MM.YYYY"). Match the configured player by nachname + vorname + team name of the league entry; expose `liga_rang` and `liga_anzahl_spieler`. If the page fails or the player is not found, the value is None; never let it break the box-score statistics.
     3. **Config: player ID** in a new options flow (Configure button) of the config entry: optional field `player_person_id` (int, the box score's `player.person.id`; the person ID stays the same across seasons, `playerId` may not). Paul = **1090674** (his `playerId` this season is 4529452). After the release set it for the U12 entry `01M9P5Z34MSHTD3AWZPY796WRP` ("Slama Jama U12") via the options flow; leave the U10 entry empty. Changing the option reloads the entry.
     4. **New sensors** (only for entries whose league has `statisticType` ≠ 0; IDs follow the existing pattern `sensor.<slug(title)>_<key>`):
        - `spielerstatistik`: state = number of box scores counted (games with statistics); attribute `spieler` (list sorted by points desc: `platz` (team rank), `name` ("Vorname Nachname" or "Anonyme Spieler"), `nummer` (last jersey number), `person_id`, `spiele`, `punkte`, `schnitt` (points per game, 1 decimal), `dreier`, `freiwuerfe` ("made/attempted"), `fouls`, `ist_spieler` (true for the configured player)), `stand` (date of the newest game counted), `quelle`. Exclude `spieler` from the recorder (`_unrecorded_attributes`).
        - `spieler_schnitt` (only when `player_person_id` is set): state = configured player's points per game (float, 1 decimal, unit "Pkt./Spiel", state_class measurement); attributes `name`, `person_id`, `player_id`, `nummer`, `punkte`, `spiele`, `dreier`, `freiwuerfe`, `fouls`, `team_rang`, `liga_rang`, `liga_anzahl_spieler`, `letztes_spiel_punkte` (points in the team's latest game with statistics, None if he did not play), `letztes_spiel_datum`. If the player is not found in any box score: state unknown, attribute `hinweis` "Spieler nicht gefunden".
        Expected values today (U12 entry, person 1090674): `sensor.slama_jama_u12_spieler_schnitt` = 10.0, punkte 40, spiele 4, dreier 5, freiwuerfe "1/2", fouls 1, team_rang 3, liga_rang 13; `sensor.slama_jama_u12_spielerstatistik` = 6 (games with box scores so far: matchdays 2, 3, 4, 5, 7, 8), 11 rows incl. "Anonyme Spieler" (39 pts).
     5. **Tests**: record fixtures for the 6 box scores of Gröbenzell 2 (match IDs from `tests/fixtures/spielplan_53840.json`) and the statistics HTML; unit tests in `logic.py` style (HA-free) for aggregation, anonymous handling, configured player, league-rank parsing (latin-1, `****` rows) and a missing box score; extend `tests_ha` for the options flow and the two sensors. README and translations (de/en: "Spielerstatistik", "Punkte pro Spiel" / "Player statistics", "Points per game"; options flow texts) updated.
   - Why: The user wants the U12 player statistics of Slama Jama on Paul's dashboard: a pop-up with all players and Paul's points per game on the widget. The statistics page has no player IDs; the box scores do (person ID), so the user can tell the integration which player is Paul.
   - Done when: v0.2.0 released and installed via Marketplace, HA restarted once, "Last release" says "Installed in HA (...): OK"; all tests green; option `player_person_id` = 1090674 set on the U12 entry; `sensor.slama_jama_u12_spieler_schnitt` shows 10.0 (or the new value if the 2026-12-13 game's box score is already in: then it equals the statistics page's "Schnitt" for Leinmüller Paul) and `sensor.slama_jama_u12_spielerstatistik` lists all players matching the statistics page; no statistics entities (or none with data) for U10; the 8 existing sensors unchanged; no `dbb_basketball` errors in the system log; CHANGELOG Dashboard notes list the new entities and attributes.
   - Dashboard: `kinder-paul` / view `sport` / Slama Jama column (`H.kDbb` in the HMK resource, see project doc "paul-sport-tab"). Only when the U12 switch is active and `sensor.slama_jama_u12_spieler_schnitt` has a number: show a compact badge in the column header next to the league line, e.g. "Paul 10.0 Pkt./Spiel" in the Slama Jama light blue (#3aa6d8) style; the column is nearly full (ends at y 785 of 800 at 1280×800), so the badge must not add a row (put it in the header line, or shrink something; check no overflow at 1280×800, dpr 1.5, kiosk). Tap on the badge opens a pop-up (same pattern as the VfB pop-up `#vfb`, sport view only, closed by the 90 s idle return like the VfB pop-up): title "Slama Jama U12 – Spielerstatistik", "Stand <stand>", table from attribute `spieler` with columns #, Spieler, Nr., Sp., Pkt., Schnitt, 3er, FW, Fouls; Paul's row (`ist_spieler`) highlighted in light blue; "Anonyme Spieler" row in grey italics at the end with a note "ohne Freigabe zur Veröffentlichung". In U10 mode: no badge, no pop-up. All texts German. Reload Paul's tablet display after the change.
   - Dashboard: done (2026-12-13 00:09, kinder-paul/sport, backup kinder-paul-20261213-0007.json) – HMK resource (backup HMK-resource-20261213-0007.js in dashboard-backups/): `H.kDbb` shows the badge "Paul 10.0 Pkt./Spiel" (#3aa6d8) in the league line, only in U12 mode and when `sensor.slama_jama_u12_spieler_schnitt` is a number; tap opens `#dbb`. New block `H.kDbbPop` + bubble-card pop-up `#dbb` "Slama Jama U12 – Spielerstatistik" in the sport view (same pattern/styles as `#vfb`, closed by the 90 s idle return to the overview). Checked with measure.mjs at 1280×800, dpr 1.5, kiosk: no overflow, Slama Jama column still ends at y 785, pop-up table y 142–640 with no clipped cells, Paul row highlighted, "Anonyme Spieler" last in grey italics with the note. Paul's display reloaded via `input_button.display_neu_laden_paul`.
   - Notes from Claude Code: the scorers page is now served as UTF-8 (not latin-1); the code uses the declared charset and falls back to latin-1. The "Anonyme Spieler" row is always last in `spieler` with `platz` null (it sums several players, so it gets no team rank); named players are ranked by points. Box scores give jersey number "0" for most players.

3. **2026-12-13: Jersey number: prefer real numbers over the "0" placeholder – release v0.2.1** — Done in v0.2.1. Released 2026-12-13: new `logic.pick_jersey_number` (ignores "0", most frequent number, tie → most recent game, "0" only if no other number); `aggregate_player_stats` collects the numbers per player instead of keeping the last one. On the fixtures: Paul Leinmüller 15, Lukas Stawinski 12 (tie 14/12), Benedikt Kleber 14, Anastasiia Pianykh 5 (tie 12/5), Dragos Mihail Bilibau 4, Paul Leberle 9, Emmanuel Terán-Tambaco 7, Leon Truxa 15, Oskar Berger 13, Tobias Keller 6. 3 new unit tests (fixtures, only-"0" player, ties), 32 green. Install result under "Last release".
   - What: In `logic.py` player aggregation (the `nummer` field, currently `row["nummer"] = line["nummer"] or row["nummer"]`, i.e. the number of the most recent game), pick the number per player like this: count the numbers over all of the player's box scores, ignoring "0"; take the most frequent one, on a tie the one from the most recent game; use "0" only if the player never had another number. Applies to the `spieler` list of `sensor.<entry>_spielerstatistik` and the `nummer` attribute of `sensor.<entry>_spieler_schnitt`. Background: DBB box scores enter "0" as a placeholder number in some games (seen 2026-12-13: almost all Slama Jama Gröbenzell 2 players show "0" because their latest box score has "0"). Numbers seen per player in the current fixtures: Paul Leinmüller {15, 0}, Lukas Stawinski {12, 14, 0}, Benedikt Kleber {14, 0}, Anastasiia Pianykh {12, 5, 0}, Dragos Mihail Bilibau {4, 0}, Paul Leberle {9, 0}, Emmanuel Terán-Tambaco {7, 0}, Leon Truxa {15, 0}, Oskar Berger {13, 0}, Tobias Keller {6, 0}. Unit tests on the existing box-score fixtures for this rule (incl. a player with only "0" and a tie). No new, renamed or removed entities.
   - Why: The pop-up "Slama Jama U12 – Spielerstatistik" on kinder-paul/sport shows "Nr. 0" for nearly everyone (user wants it fixed, 2026-12-13).
   - Done when: v0.2.1 released and installed via Marketplace, HA restarted once, "Last release" says "Installed in HA (...): OK"; tests green; `sensor.slama_jama_u12_spieler_schnitt` attribute `nummer` = "15"; in `sensor.slama_jama_u12_spielerstatistik` no named player has nummer "0" (each shows one of their non-zero numbers listed above; "Anonyme Spieler" stays None); all other values unchanged; no `dbb_basketball` errors in the system log. Paul's display reloaded (`input_button.display_neu_laden_paul`) after the install so the pop-up shows the numbers.
