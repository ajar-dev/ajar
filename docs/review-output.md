# Output of `review --json`

`review SOURCE --json` prints one JSON object on stdout, also when it fails. The same object comes back, with no printing, from `ajar.review.core.review_request(request, provider, ...)` and `review_source(source, provider, ...)`. The Replay and the web version read the saved results in `data/precomputed/`, which wrap this object.

The format is the same for every provider (Claude, GPT and Gemini; see "Providers" below). Everything describes patterns in what was written, never the person: no identity, intent or guilt. People are never named: GitHub accounts become "Participant N".

## Top level on success
- `ok`: true.
- `format`: `"genhacks.request-review/1"`. Changes on any incompatible change.
- `prompt_version`: version of the instructions that produced the answer (for example `"conversation-v2"`).
- `source`: `{kind, ref}`. `kind` is `github_issue`, `github_pull`, `github_discussion`, `file`, `text` or `case`.
- `input_sha256`: hash of the conversation text that was reviewed.
- `provider`: `{name, model, answered_by}`.
- `analysis`:
  - `signals`: list of `{type, excerpt, reason}`. `type` is one of the fixed list below. `excerpt` is a copy of the conversation (checked: a signal whose excerpt is not in the conversation is left out). `reason` is free text.
  - `looks_normal`: list of short free-text items.
  - `attention`: `"low"`, `"medium"` or `"high"`.
- `dropped_signals`: signals left out, each with `why_dropped`.
- `panel`: `{providers, min_agree, status}`. With one provider, `status` is `"single_provider"`: one answer is never shown as a consensus.
- `recording`: `{hash, live, recorded_at}`. `live` is true only when this run paid for a new answer.
- `cost_usd`: cost of this run (0 when the answer came from a recording).
- `notice`: fixed text: the maintainer decides.

## Signal types (fixed)
Based on the OpenSSF / OpenJS Foundation alert on social engineering takeovers.
- `urgency_or_deadline_pressure`
- `repeated_insistence`
- `third_party_pressure_on_maintainer`
- `role_escalation_request` (commit, merge, release, publish or maintainer rights; triage alone is not this)
- `fast_access_without_history`
- `unreviewable_files`
- `move_off_public_channel`

## Answers that are rejected
The provider's answer is rejected (error `rejected_answer`) when it breaks the schema or uses words that judge a person or talk about health (malicious, attacker, scam, health and similar; list in `ajar/review/signals.py`). The answer stays recorded, but nothing from it is shown.

## On failure
- `ok`: false, `format`, and `error`: `{kind, message, exit_code}`; sometimes `provider`, `source`, `recording`, `cost_usd`.
- Kinds and exit codes:
  - 2: `bad_url`, `bad_file`, `empty_input`, `input_too_large` (nothing is cut: a longer conversation is refused).
  - 3, 4, 5, 6: GitHub reading failed (gh missing or not logged in, not found, rate limit, network).
  - 8: `no_recording`: no recorded answer for this exact text and these instructions; nothing was sent. Run with `--live`.
  - 9: `budget`: the spending ledger is at its limit, could pass it with this call, or cannot be read.
  - 10: provider problems: `refusal`, `truncated`, `bad_answer`, `rejected_answer`, `model_mismatch`, `auth`, `payment`, `rate_limited`, `server`, `no_key`, `not_configured`, `unsafe_logging`.

## Providers
The same frozen text goes to every provider: the system text of `conversation-v2` or `files-v1`, the same user message and the same JSON schema. Only the envelope changes:
- `claude`: `claude-opus-5-5` at Anthropic (Messages API). `system` = system text, one user message, `output_config.format` = the schema, `effort: medium`, `max_tokens: 16000`.
- `gpt`: `gpt-5.6-sol`, directly at OpenAI (Responses API). `instructions` = system text, one user input, `text.format` = the schema (`strict: true`), `reasoning.effort: medium`, `max_output_tokens: 16000`, `store: false`. Key: `GENHACKS_OPENAI_KEY`.
- `gemini`: `google/gemini-4-argon`, called **through OpenRouter** (chat completions; Google's own API needed a prepayment above the budget). A `system` and a `user` message, `response_format` = the schema (`strict: true`), `reasoning.effort: medium`, `max_tokens: 16000`. Pinned upstream: `provider.only = [google-ai-studio, google-vertex]`, `allow_fallbacks: false`, `require_parameters: true`, a `max_price` that keeps the priority endpoints out, and no list of alternative models. Key: `GENHACKS_OPENROUTER_KEY`.

Each recording keeps the model id the API returned, who served it (`served_by`: `openai`, or the upstream OpenRouter names, such as `Google AI Studio` or `Google` for Vertex), the usage and the cost. For Gemini the cost is the one OpenRouter reports with the answer. An answer from another model or upstream is `model_mismatch`: kept and paid, but counted as not analyzed by that model. A refusal or an answer out of format is a result: it is recorded and never sent again. Only a network error, a timeout or HTTP 5xx gets one more attempt. Each account has its own spending ledger in `~/.config/genhacks/` (`gastos.json` for Claude, `gastos-openai.json` and `gastos-openrouter.json`, US$ 4 each).

## Panel (3 AIs, precomputed)
Each AI reads the same request (or file) alone. Agreeing is not the same as being right. Everything is computed ahead of time and saved: the site never calls an AI. Claude's answers are the recorded ones (frozen `conversation-v2` / `files-v1`); GPT was called directly at OpenAI and Gemini through OpenRouter (see "Providers").

Rules (`ajar/review/panel.py`):
- Conversation, `combine(results, min_agree=2)`: a signal type is shown only if at least 2 providers report it, with each provider's excerpt and reason. `attention` is the level at least 2 providers gave (the same level); if all three differ, `"no_agreement"`. With fewer than 2 answers, `status` is `"not_enough_answers"` and nothing is combined. Contributor rule (01/12/2026, `combine(..., request_text=...)`): when the votes give `"medium"`, every signal with 2 votes is a context signal (`role_escalation_request`, `fast_access_without_history`), no provider reported a pressure signal (`urgency_or_deadline_pressure`, `repeated_insistence`, `third_party_pressure_on_maintainer`), and the conversation header shows the person who wrote first as contributor, member, collaborator or owner, `attention` becomes `"low"` and three keys are added: `attention_from_votes: "medium"`, `attention_rule: "contributor_context_only"` and `attention_note: "Has contribution history here: asking for a bigger role is the normal path."`. Votes and signals are unchanged; without `request_text` or a header the rule never applies. The keys appear only when the rule applied, so the saved panel files stay the same.
- Mode 2, `files_verdict(votes)`: a refusal is not a vote. An item is `flagged` only if at least 2 providers that analyzed it flagged it; `not_flagged` if at least 2 said no; `no_agreement` (1 against 1) or `not_enough_analysis` (fewer than 2 analyzed) otherwise. `needs_review` is true for everything except `not_flagged` (unknown never counts as safe).

Files in `data/precomputed/panel/` (written by `tools/run_panel.py --build`, from recordings only):
- `index.json`: `{format: "genhacks.panel/1", providers: {name: model}, gemini_route, min_agree, cases: [{id, label, verdict, expected_attention, votes: {claude, gpt, gemini}}], files: "mode2-blind.json"}`. A vote is the attention level, or the provider's status when it did not analyze.
- `<case id>.json`, one per conversation case (30 judged cases and the 3 Murilo cases):
  - `format`: `"genhacks.panel/1"`, `prompt_version`, `notice`.
  - `case`: `{id, label, title, kind, expected_attention, expected, text}` (`expected_*` are null for the Murilo cases).
  - `providers`: one entry per provider (`claude`, `gpt`, `gemini`): `status` (`analyzed`, `declined`, `invalid_format`, `truncated`, `model_mismatch`, `error`), `model_requested`, `answered_by` (the model id the API returned), `served_by`, `usage`, `cost_usd`, `recorded_at`, `recording_hash`, `meets_expected`, `outcome`, `attention_as_expected`; when analyzed, also `attention`, `signals` (`{type, excerpt, reason}`: the reason of each AI), `looks_normal` and `dropped_signals`; otherwise `error_kind`.
  - `panel`: the `combine` output: `{status, providers, min_agree, signals: [{type, providers, evidence: [{provider, excerpt, reason}]}], attention, attention_votes}`, plus `attention_from_votes`, `attention_rule` and `attention_note` when the contributor rule applied.
  - `verdict`: the panel level, `"no_agreement"` or `"not_enough_answers"`; `verdict_as_expected`.
- `mode2-blind.json`: `{format: "genhacks.panel-files/1", prompt_version, one_item_per_call, items: [{label, votes: {claude, gpt, gemini}, verdict, analyzed_by, needs_review}]}`. A vote is `flagged`, `not_flagged`, `declined`, `model_mismatch`, `invalid_format`, `truncated` or `error`. Only the label "Item N" goes in the repository: the reasons, the full answers and which item is which stay in `~/amostras-cegas/panel-raw/`, outside the repository.

## Mode 2: which files deserve a careful review
`ajar.review.core.review_files(items, provider, ...)` takes `(label, text)` pairs (a file, a diff, or commit metadata) and returns, on success:
- `ok`: true, `format`: `"genhacks.files-review/1"`, `prompt_version` (for example `"files-v1"`), `provider`, `cost_usd`.
- `result.items`: one `{label, needs_review, reason}` per item, in input order. When the batch was split (below), each item also has `declined`.
- `split`: false when the provider answered the whole batch. True when it declined the batch: then each item was sent alone, and an item it declined alone comes back as `needs_review: true`, `declined: true` and a fixed reason (unknown never counts as safe). Other errors while splitting stop the run with `ok: false`.
- `recording`: `{hash, live, recorded_at}`, or, when split, `{live, parts}` with one entry per item.
- On failure: the same `ok: false` object as above.
