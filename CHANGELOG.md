# Changelog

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
