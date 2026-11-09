# Ajar website

Static, dependency-free frontend for the GenHacks demo. All website changes live in this folder.

## Run locally

From the repository root:

```sh
python -m http.server 8780 --bind 127.0.0.1 --directory web/site
```

Open http://127.0.0.1:8780. Use HTTP rather than opening index.html directly: ES modules and saved JSON require a server. No npm install or build step is required.

## Saved demo and API

`js/config.js` defaults to `mode: 'mock'`. The header switch changes between Saved demo and Live API for the current page session. Saved demo contains the two supplied check outputs in `mock/`; it does not analyze arbitrary repositories or present saved results as live.

When the separately developed server is ready, set `mode: 'api'` and serve this folder from that server. Keep `apiBase: ''` for the same origin, or explicitly configure the server origin and its CORS policy. The browser sends:

```http
GET /api/check?repo=OWNER%2FREPO&intent=prepare-release
Accept: application/json
```

The endpoint must return the unchanged `ajar check --json` schema version 1 described in `../../docs/json-output.md`. Errors can return `{ "ok": false, "error": { "kind": "not_found" } }`; HTTP 429 is also recognized. Server credentials remain on the server. This folder implements no backend, stores no tokens and makes no AI calls.

## Scene and result model

The approved Claude, GPT and Gemini pixel characters are retained at small scale. Claude and GPT sit on a slowly moving seesaw with happy eyes; Gemini floats above. Clicking Check freezes the playground while the report loads. Only a valid public-repository result starts the angry red-eye sequence. Errors restore play without an invasion or a verdict.

The enlarged house sits to the right of the courtyard, with the characters higher in the viewport. Claude knocks at each door, GPT climbs and tugs at the window, and Gemini peers into the roof opening. Each attempt has its own eight-cel animation. Closed entries move slightly under their hands without opening. Shared responsive geometry keeps the house, seats, characters and entry points aligned. These routes illustrate one rule-based permission result; they are not independent model findings or vulnerability scans. A confirmed credential channel chooses the guide who signals an entrance; the others follow inside. Unknown, approval-gated and blocked results never open an entrance. The result depends on capability statuses, never the repository name. All three confirmed credential channel types are supported.

`read` is context only: the CLI does not calculate that role, so credential reach stays unknown. Admin uses the requested fixed full-control context. `triage`, `write` and `maintain` use the supplied availability and capabilities. Unread configuration never becomes a protected conclusion. The protection preview uses only the server's simulation and preserves the report of the checked configuration.

The initial viewport locks scrolling until a result is ready. Reduced-motion preference keeps the playground static and shows the final check state immediately. The animation can also be skipped manually. Dialogs support Escape, tabs support arrow/Home/End keys, and report evidence stays collapsed until requested.

## Assets and saved reviews

`assets/scene/` contains optimized layers derived from the approved park/house artwork. `assets/actors/` contains lossless transparent WebP sprites (384 x 320 per frame, eight frames per strip). New seated, angry and signaling poses include editable first-frame SVG masters. The seesaw, window, ladder and roof hatch are native SVG in `js/props.js`; trajectories are in `js/motion.js`. Initial scene assets total roughly 275 KB; all images and fonts are local or system-provided.

`data/reviews.json` is a selected web bundle of the project's existing precomputed reviews. Each record includes source path, timestamp and SHA-256 provenance. It contains two synthetic request examples and three historical 2022 analyses. These are saved Claude reviews from one provider, explicitly labeled as pre-computed examples without GPT/Gemini agreement. Other timeline years show sourced historical context, not fabricated AI reviews. Historical personal details and attack mechanics are omitted.

## Verify

With Node 20+ available:

```sh
cd web/site
npm test
```

The 26 offline tests cover supplied JSON, unknown/unavailable/gated outcomes, what-if immutability, precomputed-review provenance, seesaw attachment, responsive target alignment, distinct attempt cels, and entry gating for all three credential channels. Run the tests from the full repository checkout: provenance checks also read the original precomputed analyses outside this folder.

Browser checks performed at 1280 x 720 and 390 x 844: initial scene, reachable and blocked results, report/evidence, examples, historical replay, keyboard tabs/Escape, and API error presentation. API checks use a local test double, not the separately supplied production server. Integration with that server and deployment remain to be done by its owner.
