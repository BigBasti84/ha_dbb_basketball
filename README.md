# DBB Basketball

Home Assistant custom integration for German youth and amateur basketball leagues: results of
all teams per matchday, the next game and the league table, from the public REST data of
[basketball-bund.net](https://www.basketball-bund.net) (Deutscher Basketball Bund). No login needed.
Optionally, with a free account of the DBB.Scores app, scoresheet player statistics and the live
game (see "DBB.Scores account").

Where the DBB publishes no table (e.g. U10), the integration computes one from the results with
the DBB rules (win 2, draw 1, loss 0, forfeit loss -1; equal points by basket difference, then
baskets scored) and marks it as unofficial (`tabelle_offiziell: false`).

## Installation with HACS

1. Open HACS in Home Assistant.
2. Add custom repository `BigBasti84/ha_dbb_basketball` as type `Integration`.
3. Install the latest release.
4. Restart Home Assistant.
5. Add integration: Settings -> Devices & Services -> Add Integration -> DBB Basketball.
   Enter the permanent team ID (`teamPermanentId`), one entry per team.

Finding the team ID: `https://www.basketball-bund.net/rest/competition/spielplan/id/<liga_id>`
lists every team of a league with its `teamPermanentId`.

## Entities (per team)

Entity IDs are `sensor.<slug of the entry title>_<key>`, e.g. `sensor.slama_jama_grobenzell_u12_tabellenplatz`.

| Key | State | Main attributes |
|---|---|---|
| `tabellenplatz` | rank | `tabelle` (all rows: platz, team, spiele, siege, niederlagen, unentschieden, punkte, koerbe, gegenkoerbe, differenz), `tabelle_offiziell`, own row values, `liga`, `saison` |
| `letztes_spiel` | own score first, e.g. `86:14` | `gegner`, `heimspiel`, `ausgang` (sieg/niederlage/unentschieden), `ergebnis_heim_gast`, `datum`, `bestaetigt`, `kampflos` |
| `naechstes_spiel` | kickoff (timestamp) | `gegner`, `heimspiel`, `spieltag`, `datum`, `uhrzeit` |
| `spieltag` | current matchday number | `spiele`, `spielfrei`, `vorheriger_spieltag` / `vorherige_spiele`, `naechster_spieltag` / `naechste_spiele` |
| `spielerstatistik` (Player statistics) | number of games with a box score | `spieler` (list sorted by points: `platz`, `name`, `nummer`, `person_id`, `spiele`, `punkte`, `schnitt`, `dreier`, `freiwuerfe` "made/attempted", `fouls`, `ist_spieler`; one row "Anonyme Spieler" last), `stand` (newest counted game), `quelle`, `ausstehend` (number of pending games), `ausstehend_spiele` (list of `datum`, `gegner`, `ergebnis`) |
| `live_spiel` (Live game) | `kein_spiel` / `vor_spiel` / `laeuft` / `beendet` | `gegner`, `heimspiel`, `spielstand` (own score first), `heim`, `gast`, `punkte_heim`, `punkte_gast`, `viertel` (current period), `viertel_text` (e.g. "Viertel 4 · 0:48" while running, "Ende" after the game), `restzeit` (game clock "M:SS" left in the period), `abgeschlossene_viertel`, `stand_nach_viertel` (the period the score belongs to), `periodenzahl`, `zeit` (raw clock in ms), `viertel_ergebnisse` (list of `viertel`, `eigene`, `gegner`), `spieler_punkte`, `spieler_fouls` (configured player, from the box score), `status_roh` (`NOT_STARTED` / `LIVE` / `FINISHED` / `CLOSED`), `anpfiff`, `sekunden_bis_anpfiff` (while `vor_spiel`), `beendet_um`, `ausblenden_um` (end + 90 min), `spiel_id`, `fehler`, `aktualisiert` |
| `binary_sensor.<slug>_spiel_laeuft` (Game running) | on while `live_spiel` is `laeuft` | `spielstand`, `viertel`, `fehler` |
| `spieler_schnitt` (Points per game) | points per game of the configured player (Pkt./Spiel) | `name`, `person_id`, `player_id`, `nummer`, `punkte`, `spiele`, `dreier`, `freiwuerfe`, `fouls`, `team_rang`, `liga_rang`, `liga_anzahl_spieler`, `letztes_spiel_punkte`, `letztes_spiel_datum` (latest game with counted statistics), `letztes_spiel_status` (erfasst / ausstehend / nicht gespielt), `statistik_ausstehend`, `dbb_punkte`, `dbb_spiele`, `dbb_schnitt`, `dbb_stand` (the DBB scorers page's values as a cross-check); `hinweis` "Spieler nicht gefunden" if the player is in no box score |

### Player statistics

Only for leagues with DBB statistics (`statisticType` ≠ 0, e.g. U12; U10 leagues have none).
The team's statistics are summed from the public box scores of its played games
(`/rest/match/id/<matchId>/boxscore`); a game counts once its box score is entered. "Games" of a
player = number of box scores he appears in, as on the DBB statistics page. Players without
publication consent come anonymised from the DBB; they are never identified and only summed up
in one row "Anonyme Spieler" (no rank, always last).

`spieler_schnitt` appears when a player is set in the entry's options (Configure -> Player person
ID): the `player.person.id` from the box score, which stays the same across seasons. The league
rank (`liga_rang`, `liga_anzahl_spieler`) comes from the DBB scorers page
(`statistik.do?reqCode=statBesteWerfer`), matched by name and team; it is empty when the page
cannot be read.

DBB often publishes an empty box score template (all players 0 points) right after a game and
the real numbers later, sometimes never. A box score is **complete** when the team's player
points add up to its own score (forfeits count as they are). An incomplete box score of a game
that started less than 14 days ago is **pending** ("ausstehend") and not counted at all; after
14 days it counts as it is (listed players = games with 0 points), as on the DBB page.

The statistics have their own refresh schedule, separate from the league data: hourly while a
pending game started less than 48 h ago, every 3 h while any game is pending, otherwise daily
and whenever the league refresh sees a new or changed result of the team. Only complete box
scores whose result and confirmation are unchanged are not fetched again. Errors keep the last
statistics and do not affect the other sensors.

The current matchday is the latest one dated today or earlier (the most common date of its
games; DBB matchday numbers are not chronological). Results appear as soon as they are entered,
also before confirmation (`bestaetigt: false`), as on basketball-bund.net.

The league is resolved from the team ID on every refresh, so a new season needs no
reconfiguration. Polling: hourly while a game of the league started in the last 48 h has no
result, every 2 h on weekends, otherwise every 6 h.

## DBB.Scores account (optional)

**Unofficial:** this uses the backend of the DBB.Scores app (NBN23), which has no public API. It
needs your own DBB.Scores account and uses only what a **free account** gets: no Gold/premium
features, no purchases, no unlocking of paid content. Player photos are never used; players
without a name in DBB.Scores are only shown in the combined "Anonyme Spieler" row.

Add it via Settings -> Devices & Services -> Add Integration -> DBB Basketball ->
**DBB.Scores-Konto** (one account for all teams):

- **Anmelden** (Sign in): API key (Firebase Web API key of the DBB.Scores app), e-mail and password.
  Only a refresh token is stored, not the password.
- **Passwort per E-Mail festlegen** (Set password by e-mail): the app creates accounts with a
  generated password. This sends a password-reset mail; set a password with its link, then sign in.

If the sign-in expires, a re-authentication appears under Devices & Services and a notification
"DBB.Scores-Anmeldung abgelaufen"; until then the DBB data is used.

Per team, set the **DBB.Scores player ID** (Configure, `nbn23_player_fid`: the player fid in
DBB.Scores = the DBB `playerId` of this season) for the player's scoresheet values and live points.

With an account:

- **Statistics** (`spielerstatistik`, `spieler_schnitt`) come from the scoresheets in DBB.Scores
  (also for leagues without DBB statistics, e.g. U10), `quelle` "DBB.Scores (Spielbericht)". These
  values differ from the official DBB values on purpose (e.g. a game decided as a forfeit keeps
  its played statistics); `dbb_*` and `liga_rang` still come from the DBB page. Refreshed daily,
  after a new or changed result, and right after each game of the team: when the game turns
  `FINISHED` (final whistle) and once more at `CLOSED` (scoresheet closed, about 2 min later).
- **Live game**: from 60 min before kickoff (`vor_spiel`) until the game is `CLOSED` (at most 3 h
  after kickoff). Before the game the match (`Match`) is read every 10 min, from kickoff − 5 min
  the match and the box score (`MatchBoxscore`, whole game) every 60 s, as the app does; the box score is only parsed again when the completed periods, the status or the
  total score changed. No live requests outside this window and none after `CLOSED`.
  **Free account:** the score, the period results and the box score (points, fouls) update only
  at the end of each period (`stand_nach_viertel` says which period the score belongs to, e.g. 3
  while period 4 is running); the game clock (`restzeit`) and the current period (`viertel`)
  update live. After the final whistle (`FINISHED`) the final score incl. the last period is
  there; `beendet` is shown for 90 min after the end (`beendet_um`, `ausblenden_um`).
  After 5xx / network errors no DBB.Scores request is sent for 1, 5, 15 min, then hourly, until
  it answers again (the DBB data is used meanwhile).

Without an account, or when DBB.Scores fails, the statistics come from the DBB box scores as
described above (`quelle` "DBB (offiziell)") and `live_spiel` is `kein_spiel` with `fehler`.

## Repository structure

- `custom_components/dbb_basketball/logic.py` – pure logic (parsing, table, matchdays, polling interval, player statistics, scorers page), unit tested
- `custom_components/dbb_basketball/nbn23_logic.py` – pure logic for the DBB.Scores data (statistics, live state, live window), unit tested
- `custom_components/dbb_basketball/api.py` – REST client; `nbn23.py` – DBB.Scores client (sign-in, GraphQL), `nbn23_queries.py` – the app's GraphQL documents
- `custom_components/dbb_basketball/coordinator.py`, `sensor.py`, `binary_sensor.py`, `config_flow.py` – HA glue
- `tests/` – pytest unit tests on recorded API data (`python -m pytest tests`, only pytest needed)
- `tests_ha/` – setup and config flow in a real HA core (`pip install pytest-homeassistant-custom-component`, then `python -m pytest tests_ha -o asyncio_mode=auto`); not run in CI
