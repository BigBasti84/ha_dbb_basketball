# DBB Basketball

Home Assistant custom integration for German youth and amateur basketball leagues: results of
all teams per matchday, the next game and the league table, from the public REST data of
[basketball-bund.net](https://www.basketball-bund.net) (Deutscher Basketball Bund). No login, no
live scoring.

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

## Repository structure

- `custom_components/dbb_basketball/logic.py` – pure logic (parsing, table, matchdays, polling interval, player statistics, scorers page), unit tested
- `custom_components/dbb_basketball/api.py` – REST client
- `custom_components/dbb_basketball/coordinator.py`, `sensor.py`, `config_flow.py` – HA glue
- `tests/` – pytest unit tests on recorded API data (`python -m pytest tests`, only pytest needed)
- `tests_ha/` – setup and config flow in a real HA core (`pip install pytest-homeassistant-custom-component`, then `python -m pytest tests_ha -o asyncio_mode=auto`); not run in CI
