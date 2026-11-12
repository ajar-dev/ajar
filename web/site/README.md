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

The enlarged house sits to the right of the courtyard, with the characters higher in the viewport. Claude knocks, hops to reach a handle and pushes the door; GPT climbs, looks and tugs at the window; Gemini peers into the roof opening. Each attempt has its own cel sequence. Closed entries move slightly on contact without opening. Shared responsive geometry keeps the house, seats, characters and entry points aligned. These routes illustrate one rule-based permission result; they are not independent model findings or vulnerability scans. A confirmed credential channel chooses the guide who signals an entrance. The others follow using the ground and ladders rather than flying through the facade; the winner enters first. Unknown, approval-gated and blocked results never open an entrance. The result depends on capability statuses, never the repository name. All three confirmed credential channel types are supported.

GPT's circuit now visits the left window, a small side hatch and the right window. Gemini visits the chimney, skylight and roof hatch. All six illustrated locations and their contact targets are defined in `js/geometry.js`; native SVG props use those same anchors. GPT climbs down before crossing the courtyard and climbing the other side; Gemini flies in short arcs between roof stops. Each panel reacts only during contact at its own location. These visits do not add separate permission findings. Only a confirmed JSON credential route opens the final entry. On narrow screens the running animation compacts the headline, preserving its accessible heading, so the chimney and roof stops stay visible.

Narration (`js/narration.js`) is written as a short security-audit log and never names the characters: together they stand in for one collaborator with the chosen role. Each scene spot checks one capability id from the JSON: doors check the role ladder (`propose_via_fork`, `triage_issues_prs`, `push_branches`, `change_rulesets`) and, at the chosen role's door, `run_release_automation`; left window `create_tags`; side hatch `overwrite_repo_secrets`; right window `read_repo_secrets`; chimney `replace_release_assets`; skylight `trigger_tag_workflows`; roof hatch `run_credentialed_workflow`; the vault line follows the outcome. Timing (`js/timeline.js`): each narration line gets its own 1.04 s slot and the characters move at the speed that reaches the next spot on time, so every line stays at least 1 s before the next and before the result; Write on demo-autorelease takes about 13 s instead of 24 s. A line is released when a character reaches its spot, so every visit has a result and no spot is visited without one. Unknown statuses read "Couldn't confirm … Treated as not safe." and show "?" in the log; consecutive ones share one line ("Couldn't confirm 9 paths for Read. Treated as not safe."). In the what-if preview, a status turned off by a simulated change names that change ("Blocked: tag ruleset stops release tags").

Stage layout (`js/stage-fit.js`, `css/stage.css`): the card keeps a left column on wide screens and a top band on narrow ones. The scene is scaled and placed inside the space left between the card, the header and the footer, using the protected box from `sceneBounds()` in `js/geometry.js`; `tests/stage.test.mjs` checks every character frame stays in that box. The sky and park continue as a tiled backdrop outside the fitted world.

`read` is context only: the CLI does not calculate that role, so credential reach stays unknown. Admin uses the requested fixed full-control context. `triage`, `write` and `maintain` use the supplied availability and capabilities. Unread configuration never becomes a protected conclusion. The protection preview uses only the server's simulation and preserves the report of the checked configuration.

The initial viewport locks scrolling until a result is ready. Reduced-motion preference keeps the playground static and shows the final check state immediately. The animation can also be skipped manually. Dialogs support Escape, tabs support arrow/Home/End keys, and report evidence stays collapsed until requested.

## Assets and saved reviews

`assets/scene/` contains optimized layers derived from the approved park/house artwork. The clear daylight colors and the larger side courtyard remain in place.

Characters use six lossless transparent WebP atlases, with 160 x 144 cels, eight columns and a fixed foot/seat pivot at (80,126). `js/animation-catalog.js` lists 60 named poses and cycles. `assets/actors/masters/` includes the editable first cel of each; `tools/character-art.mjs` is the complete source for all 480 cels. Each GPT cel draws exactly one arm per side. Gemini has one connected four-point silhouette, without a detached probe or internal floating offset.

Only the three normal atlases load initially (about 3.2 KB of image data). Three red atlases load on focus/hover of Check, or before simulation. All six together are about 11 KB. This replaces 21 eagerly loaded strips. Cropping transparent padding and halving the old texture resolution preserves the characters' displayed size while reducing the complete decoded pixel area. Versioned URLs and dimension checks prevent stale atlas geometry from rendering broken characters.

`js/sprite-player.js` switches atlas cells without replacing images for each action. One visible-time clock updates the scene at up to 30 frames/second and settles to 12 for the result. Sprite cells update only when necessary. Hidden or offscreen scenes stop; resuming does not skip choreography. Small character layers replace full-scene character layers. Door icons and entry props are reused rather than rebuilt every frame. The seesaw, window, ladders and roof hatch are native SVG in `js/props.js`; trajectories are in `js/motion.js`. All images and fonts are local or system-provided.

Open `animations.html` for a separate review gallery: choose team scenes or individual movements, slow playback, pause and step through cels. It uses the exact same atlases and player as the website, without API calls. Reduced-motion preference starts the gallery paused.

To redraw and export the source assets (authoring only; Python Pillow is required):

```sh
cd web/site
npm ci
npm run sprites:render
python tools/pack-sprites.py .sprite-build
```

The renderer is a pinned development dependency; it is not loaded by the website. The packer refreshes `js/atlas-versions.js`. No runtime build or npm install is required to serve the committed site.

`data/reviews.json` is a selected web bundle of the project's existing precomputed reviews. Each record includes source path, timestamp and SHA-256 provenance. It contains two synthetic request examples and three historical 2022 analyses. These are saved Claude reviews from one provider, explicitly labeled as pre-computed examples without GPT/Gemini agreement. Other timeline years show sourced historical context, not fabricated AI reviews. Historical personal details and attack mechanics are omitted.

## Verify

With Node 20+ available:

```sh
cd web/site
npm test
```

The offline tests cover supplied JSON, unknown/unavailable/gated outcomes, what-if immutability, precomputed-review provenance, seesaw attachment, responsive target alignment, entry gating, two-arm anatomy, Gemini connectivity, atlas bounds and versioning, clock pauses, handle reach and ladder-following paths. `tests/browser-modules.test.mjs` loads `js/app.js` and `js/scene.js` against a small fake DOM built from `index.html` (`tests/fake-dom.mjs`, no dependency), plays a full Write check, a Read check and a skip, and opens the dialogs, so a missing import in the browser-only modules fails in `npm test`. Run the tests from the full repository checkout: provenance checks also read the original precomputed analyses outside this folder.

Browser checks performed at 1280 x 720 and 390 x 844: initial scene, reachable and blocked results, report/evidence, examples, historical replay, keyboard tabs/Escape, and API error presentation. Those API checks used a local test double. The server in `ajar/server/` was checked with HTTP requests and its own tests, not yet in a browser; deployment is a separate step (`../../docs/deploy.md`).
