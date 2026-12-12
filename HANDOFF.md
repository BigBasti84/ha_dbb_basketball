# Handoff

Shared between Claude Code (code changes and releases) and Claude Cowork (installs updates, maintains dashboards).

## Last release

- Integration: DBB Basketball (`dbb_basketball`)
- Version: v0.1.0
- Released: 2026-12-12
- Changes and entity changes: `CHANGELOG.md` → `## [0.1.0]` → "Dashboard notes"
- Home Assistant update entity: `update.dbb_basketball_update`
- Release failed (2026-12-12): tag `v0.1.0` pushed (commit 52dba24), but the Release workflow failed in "HACS validation" (hassfest passed), so no GitHub release was created – https://github.com/BigBasti84/ha_dbb_basketball/actions/runs/49033027364. Reason: GitHub repository metadata, not code: "The repository has no description" and "The repository has no valid topics" (https://hacs.xyz/docs/publish/include#check-repository). Fix: set a repository description and topics (e.g. `home-assistant`, `hacs`, `basketball`) in the GitHub repo settings, then re-run *Actions → Release → Run workflow* with tag `v0.1.0` (the tag stays as it is). Also a warning (not blocking): manifest has no `categories`. Not installed in HA; the HACS custom repository and the two config entries (request 1, steps 3–4) are still to do.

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

1. **2026-12-12: First release v0.1.0, install via HACS, set up Paul's two teams**
   - What: The code for v0.1.0 was written and tested in the chat (18 unit tests in `tests/`, 3 HA-core tests in `tests_ha/`, live check against basketball-bund.net on 2026-12-12). No code changes needed.
     1. Check: `python -m pytest tests -q` green; manifest version 0.1.0; CHANGELOG `## [0.1.0]` has `### Dashboard notes`.
     2. Release v0.1.0 per CLAUDE.md (tag `v0.1.0`), Release workflow green.
     3. In HA: add custom repository `BigBasti84/ha_dbb_basketball` (type Integration) in HACS, install v0.1.0, restart HA once.
     4. Add two config entries of `dbb_basketball`: team ID `313156`, name left empty (title becomes `Slama Jama Gröbenzell U12`), and team ID `165476` (title `Slama Jama Gröbenzell U10`).
   - Why: Paul's basketball results and standings (U10 + U12) for the kids dashboard; data source evaluation in project doc `dbb-basketball-datenquelle.md`.
   - Done when: v0.1.0 released; installed via HACS; "Last release" says "Installed in HA (...): OK"; the 8 entities from the CHANGELOG Dashboard notes exist and are not unavailable; `sensor.slama_jama_grobenzell_u12_tabellenplatz` has `tabelle_offiziell: true` and 8 table rows, `sensor.slama_jama_grobenzell_u10_tabellenplatz` has `tabelle_offiziell: false` and 7 rows; no `dbb_basketball` errors in the system log. If adding the config entries is not possible from Claude Code, write "Blocked" with the reason (the chat adds them).
   Blocked (2026-12-12): tag `v0.1.0` is pushed, but the Release workflow failed in HACS validation because the GitHub repo has no description and no topics (details and run URL under "Last release"). Please set the description and topics in the GitHub repo settings and re-run the Release workflow for tag `v0.1.0` (or tell Claude Code to do it), then remove this Blocked line so the next run installs it and adds the config entries.

## Dashboard requests

<!--
Cowork: add a request here only when a dashboard needs something the integration
does not provide (new entity, attribute or service). One bullet per request, with
the date and what the card needs.
Claude Code: when a release delivers a request, move it to "Done" with the version.
-->

_No open requests._

## Done

_Nothing yet._
