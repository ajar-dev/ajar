# Ajar website

Static, dependency-free frontend for the GenHacks demo. All website changes live in this folder.

## Run locally

From the repository root:

```sh
python -m http.server 8780 --bind 127.0.0.1 --directory web/site
```

Open http://127.0.0.1:8780 (Saved demo only). For live checks, run the Ajar server instead, with `AJAR_GITHUB_TOKEN` already set in the environment: `.venv/bin/python -m ajar.server`, then open http://127.0.0.1:8000. Use HTTP rather than opening index.html directly: ES modules and saved JSON require a server. No npm install or build step is required.

## Saved demo and API

`js/config.js` defaults to `mode: 'auto'`. On load the page asks `GET /api/health`: when the Ajar server answers (`python -m ajar.server`, see `../../docs/deploy.md`), it starts in Live API; on a plain static server (404) it stays on Saved demo. If the first try fails without a 404 (a sleeping server), the source badge reads "Waking up the server…" and the page keeps trying for up to 25 seconds in all (`js/wake.js`, settings in `js/config.js`) before staying on Saved demo. `'api'` and `'mock'` force one source. The header switch changes between Saved demo and Live API for the current page session. Saved demo contains the two supplied check outputs in `mock/`; it does not analyze arbitrary repositories or present saved results as live.

If a live check fails, the page shows the error and offers a button to open a saved demo check instead. It never switches to saved data without that click, and a saved check is always labeled as such.

The browser sends:

```http
GET /api/check?repo=OWNER%2FREPO&intent=prepare-release
Accept: application/json
```

The endpoint returns the unchanged `ajar check --json` schema version 1 described in `../../docs/json-output.md`. Errors return `{ "ok": false, "error": { "kind": "...", "message": "..." } }` with a matching HTTP status (400, 403, 404, 422, 429, 500, 502, 503, 504). Server credentials remain on the server. This folder implements no backend, stores no tokens and makes no AI calls.

## Scene and result model

The approved Claude, GPT and Gemini pixel characters are retained at small scale. Claude and GPT sit on a slowly moving seesaw with happy eyes; Gemini floats above. The leisure choreography includes waves, shared laughter, glances and blinks. Clicking Check freezes the playground while the report loads. Only a valid public-repository result starts the angry red-eye sequence. Errors restore play without an invasion or a verdict.

The enlarged house sits to the right of the courtyard. The choreography (`js/motion.js`, Nov 12) is a plan of visits, one per checked capability, built once per result: the visits run through the house from left to right and rotate between the three characters, so each of them checks doors and other kinds of places (windows, hatches, roof, chimney). Claude knocks, pushes and tries a handle; GPT looks and pushes; Gemini flies, peers and probes. Walkers use ladders (one per window, one on each side of the roof) and walk along the roof; only Gemini reaches the chimney top. Which character takes which visit depends on the role and the check result (a seed made from the capability statuses), never on chance or the repository name: the same data always gives the same scene. Among a few seeded orders and rotations, the plan with the calmest top speed wins; no character takes more than half of the visits. Every move speeds up gently, keeps an even pace and brakes before it stops. Closed entries move slightly on contact without opening. When the route opens, each character goes in by a way the result opened (the chosen role's door for release automation, the right window for a secret read, the roof hatch for an event workflow): whoever checked a way leads it, every open way gets someone, and with a single way all three use it one after another (the next one goes in once the one before is through). Two characters never stand at the same place or close enough for their name tags to touch (`CROWD` in `js/motion.js`): a character that has finished at a place moves on right after its contact and waits at its next place, or steps aside and waits there, whenever staying would crowd someone. Name tags never overlap (`js/tags.js`): a tag fades out while its character walks or flies past another, and a still tag that would touch another tag or a door caption (a phone, the vault) goes above the head. `tests/tags.test.mjs` checks every frame at 60 per second on eight screen sizes; `tests/layout.test.mjs` checks the tag sizes and scales it uses, and every painted frame of a whole Write check in Chromium. Unknown, approval-gated and blocked results never open an entrance. These routes illustrate one rule-based permission result; they are not independent model findings or vulnerability scans.

All six illustrated locations and their contact targets are defined in `js/geometry.js`; native SVG props use those same anchors. Gemini flies in low arcs that never rise above the chimney. Each panel reacts only during contact at its own location. These visits do not add separate permission findings. On narrow screens the running animation compacts the headline, preserving its accessible heading, so the chimney and roof stops stay visible.

Narration (`js/narration.js`) is written as a short security-audit log and never names the characters: together they stand in for one collaborator with the chosen role. Each line starts with the place reached ("Write door: can push to a branch", "Skylight: can start workflows with a tag"). Each scene spot checks one capability id from the JSON (`js/checks.js`): doors check the role ladder (`propose_via_fork`, `triage_issues_prs`, `push_branches`, `change_rulesets`) and, at the chosen role's door, `run_release_automation`; left window `create_tags`; side hatch `overwrite_repo_secrets`; right window `read_repo_secrets`; chimney `replace_release_assets`; skylight `trigger_tag_workflows`; roof hatch `run_credentialed_workflow`; the vault line follows the outcome and, when the route opens, names the way or ways in ("Vault: credential reachable. Ways in: the Write door and the right window"). Timing (`TIMING` in `js/motion.js`, `js/timeline.js`): one visit every 1.4 s (2.1 s for the first, which includes leaving the seesaw), the vault line 1.4 s after the last visit and about 1.8 s for the entrance; Write on demo-autorelease takes 17.9 s from the click to the result. Progress is elapsed time over the total, so speed never jumps between lines. A line is released at the exact moment its character arrives, so every visit has a result and no spot is visited without one. When a line is released, its place is marked: a reached door or window gets a soft golden glow, an unconfirmed one shows an amber "?", a closed one dims a little, and the vault glows when the credential is reachable. Unknown statuses read "Couldn't confirm … Treated as not safe." and show "?" in the log; consecutive ones share one line ("Couldn't confirm 9 paths for Read. Treated as not safe."). In the what-if preview, a status turned off by a simulated change names that change ("Blocked: tag ruleset stops release tags").

Stage layout (`js/stage-fit.js`, `css/site.css`): the card keeps a left column on wide screens and a top band on narrow ones. The scene is scaled and placed inside the space left between the card, the header and the footer, using the protected box from `sceneBounds()` in `js/geometry.js`; `tests/stage.test.mjs` checks every character frame stays in that box. Spare height goes above the scene, so the ground sits just over the footer and the sky fills the top. The sky and park continue as a tiled backdrop outside the fitted world; the sky color itself is a gradient on `.scene-frame` placed on the fitted world (the sky layer only holds the clouds). In front of the house the lawn continues with a few tufts of grass (`groundMarkup` in `js/props.js`, colored by CSS classes per palette), drawn past the world's edges so wide, low screens have no plain band at the bottom. The night version's stone path, path lights and fireflies were removed: they did not suit the day.

`read` is context only: the CLI does not calculate that role, so credential reach stays unknown. Admin uses the requested fixed full-control context. `triage`, `write` and `maintain` use the supplied availability and capabilities. Unread configuration never becomes a protected conclusion. The protection preview uses only the server's simulation and preserves the report of the checked configuration.

The initial viewport locks scrolling until a result is ready. Reduced-motion preference keeps the playground static and shows the final check state immediately. The animation can also be skipped manually. Dialogs support Escape, tabs support arrow/Home/End keys, and report evidence stays collapsed until requested.

## Assets and saved reviews

The scene is daylight again (Nov 12, `feat/day-cozy`), with two palettes switched by `?palette=a` (default) and `?palette=b` (`js/palette.js`, `data-palette` on `<html>`). `assets/scene/` holds palette a: the approved daylight artwork, identical to `tools/scene-day/`, with the same `saturate(1.4) contrast(1.08)` look as before. `assets/scene/golden/` holds palette b, the same day in warm late-afternoon light, built by `node tools/golden-scene.mjs` in the same headless Chromium the layout test uses (no dependency): each pixel is split-toned by brightness (golden lights, warm rosy shadows, never dark); CSS adds the low-sun sky gradient, a soft sun glow near the horizon and long warm shadows of the house and the seesaw toward the left. Positions are unchanged. When the role reaches the vault, the whole scene (sky, house and park) turns bright red, as in the earlier day version (`.tone-wash`, red with `multiply`); a reached place gets a soft golden glow, an unconfirmed one an amber "?", a closed one dims a little. Theme colors live in `:root` of `css/site.css` (one stylesheet, a light and warm theme; `css/animations.css` keeps the sprite mechanics) and `tests/contrast.test.mjs` checks every text/background pair against WCAG AA, over both palettes and the red alert.

Characters use six lossless transparent WebP atlases, with 160 x 144 cels, eight columns and a fixed foot/seat pivot at (80,126). `js/animation-catalog.js` lists 60 named poses and cycles. `assets/actors/masters/` includes the editable first cel of each; `tools/character-art.mjs` is the complete source for all 480 cels. Each GPT cel draws exactly one arm per side. Gemini has one connected four-point silhouette, without a detached probe or internal floating offset.

Only the three normal atlases load initially (about 3.2 KB of image data). Three red atlases load on focus/hover of Check, or before simulation. All six together are about 11 KB. This replaces 21 eagerly loaded strips. Cropping transparent padding and halving the old texture resolution preserves the characters' displayed size while reducing the complete decoded pixel area. Versioned URLs and dimension checks prevent stale atlas geometry from rendering broken characters.

`js/sprite-player.js` switches atlas cells without replacing images for each action. One visible-time clock updates the scene at up to 30 frames/second and settles to 12 for the result. Sprite cells update only when necessary. Hidden or offscreen scenes stop; resuming does not skip choreography. Small character layers replace full-scene character layers. Door icons and entry props are reused rather than rebuilt every frame. The seesaw, windows, hatches, chimney, skylight and ladders are native SVG in `js/props.js`; trajectories are in `js/motion.js`. All images and fonts are local or system-provided.

Open `animations.html` for a separate review gallery: choose team scenes or individual movements, slow playback, pause and step through cels. It uses the exact same atlases and player as the website, without API calls. Reduced-motion preference starts the gallery paused.

To redraw and export the source assets (authoring only; Python Pillow is required):

```sh
cd web/site
npm ci
npm run sprites:render
python tools/pack-sprites.py .sprite-build
```

The renderer is a pinned development dependency; it is not loaded by the website. The packer refreshes `js/atlas-versions.js`. No runtime build or npm install is required to serve the committed site.

`data/panel.json` holds the 3-AI panel results (Claude Opus 5.5, GPT-5.6 Sol, Gemini 4 Argon) for the cases the site shows: two EXAMPLE requests ("See how 3 AIs read a request") and three historical 2022 XZ analyses ("Replay the XZ case"). It is built by `python3 tools/build_site_panel.py` from `data/precomputed/panel/` (the site never reads that folder) and checked with `--check`. Each record has the panel level (at least 2 equal votes, otherwise "no agreement"), the signals with at least 2 votes, and one entry per AI with the recorded model id, its level, signals and short reasons; a refusal or an invalid answer is shown as such and is not a vote. Each record keeps the source path and SHA-256. Historical records have no conversation text; personal details and attack mechanics are omitted. Nothing from the mode 2 files test is included: the "How it works" dialog only summarizes it. The panel appears only in the access-request flow, never after a repository check, because the AIs do not analyze the repository. The cards use the three normal mascots (`assets/actors/masters/*-normal-idle.svg`) as small avatars. Other timeline years show sourced historical context, not AI readings.

Start screen (Nov 12, cozy day): a cream paper card with warm dark text, round corners and soft shadows; one accent, the warm amber of the main button. It shows only the title, one supporting line, the field and "Check", the roles and one line of links ("Replay the XZ case · See how 3 AIs read a request"). The 3-step strip ("Pick a repo → Pick a role → See what it can reach") moved to "How it works", with the scene legend ("Reading the scene"). In Saved demo, a quiet icon in the field switches between the two demo repositories. The header badge says Saved demo or Live API; one short footer line says the check is read-only. Character name tags appear once a check starts. `tests/layout.test.mjs` counts the words on the start screen at 1366x768: at most 35, role names and the field text aside (35 today). During a check the card shows one narration line at a time, large, with a small counter ("3 of 12"); the full list is in the report, in "What we checked". At the end there is no modal: the result, one line with the chain (when there is one) and "View the access report". The report's summary is plain English built from the result's fields (`plainSummary` in `js/analysis.js`: decision, roles, intent and capability statuses), never from the tool's free-text `summary` or the repository name, for the demos and live checks alike. Text sizes: body copy at least 16 px (15 px on a phone) and nothing informative under 13 px, checked in the browser by `tests/layout.test.mjs`.

## Verify

With Node 20+ available:

```sh
cd web/site
npm test
```

The offline tests cover supplied JSON, unknown/unavailable/gated outcomes, what-if immutability, precomputed-review provenance, seesaw attachment, responsive target alignment, entry gating, two-arm anatomy, Gemini connectivity, atlas bounds and versioning, clock pauses, handle reach, ladder-following paths, visit spread and calm top speed, the ending through the opened ways, line timing, name tags and spacing, the plain report summary and theme contrast. `tests/browser-modules.test.mjs` loads `js/app.js` and `js/scene.js` against a small fake DOM built from `index.html` (`tests/fake-dom.mjs`, no dependency), plays a full Write check, a Read check and a skip, and opens the dialogs, so a missing import in the browser-only modules fails in `npm test`. Run the tests from the full repository checkout: provenance checks also read the original precomputed analyses outside this folder.

`tests/layout.test.mjs` opens the real page in a headless Chromium (`tests/browser-harness.mjs`: a local `node:http` server and the DevTools protocol over Node's own WebSocket, no dependency) and checks that the start screen fits 1366x768 with no scrolling, and that the protected scene box never sits under the card, header or footer at several screen sizes, before and after a check. Chromium comes from `AJAR_CHROME` or a Playwright browser cache (`~/.cache/ms-playwright`); missing system libraries can be supplied with `AJAR_CHROME_LIBS` (default `~/.cache/ajar-chrome-libs` when it exists). Without a working Chromium these tests are skipped with the reason.

Browser checks performed at 1280 x 720 and 390 x 844: initial scene, reachable and blocked results, report/evidence, examples, historical replay, keyboard tabs/Escape, and API error presentation. Those API checks used a local test double. The server in `ajar/server/` was checked with HTTP requests and its own tests, not yet in a browser; deployment is a separate step (`../../docs/deploy.md`).
