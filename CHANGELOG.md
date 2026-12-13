# Changelog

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
