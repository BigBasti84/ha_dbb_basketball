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

The current matchday is the latest one dated today or earlier (the most common date of its
games; DBB matchday numbers are not chronological). Results appear as soon as they are entered,
also before confirmation (`bestaetigt: false`), as on basketball-bund.net.

The league is resolved from the team ID on every refresh, so a new season needs no
reconfiguration. Polling: hourly while a game of the league started in the last 48 h has no
result, every 2 h on weekends, otherwise every 6 h.

## Repository structure

- `custom_components/dbb_basketball/logic.py` – pure logic (parsing, table, matchdays, polling interval), unit tested
- `custom_components/dbb_basketball/api.py` – REST client
- `custom_components/dbb_basketball/coordinator.py`, `sensor.py`, `config_flow.py` – HA glue
- `tests/` – pytest unit tests on recorded API data (`python -m pytest tests`, only pytest needed)
- `tests_ha/` – setup and config flow in a real HA core (`pip install pytest-homeassistant-custom-component`, then `python -m pytest tests_ha -o asyncio_mode=auto`); not run in CI
