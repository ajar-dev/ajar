"""The request review: fixed vocabulary, providers, recordings, spending control, key safety, inputs, cases.

No network and no API calls: the Claude client is a fake, and the cases use recorded answers.
"""
import ast
import contextlib
import hashlib
import io
import json
import os
import stat
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

from ajar import cli
from ajar.review import cases as cases_mod
from ajar.review import core, panel, prompts, render, signals
from ajar.review.cases import PRECOMPUTED_DIR, check_expectations, load_cases
from ajar.review.inputs import InputError, from_github, from_text, load_input
from ajar.review.keyfile import KeyFileError, Secret, load_key, scrub
from ajar.review.prompts import SYSTEM_PROMPT
from ajar.review import providers as providers_mod
from ajar.review.providers import (ClaudeProvider, OpenAIProvider, OpenRouterGeminiProvider, PlaceholderProvider,
                                   ProviderReply, Task)
from ajar.review.recordings import RecordStore
from ajar.review.spend import Ledger, call_cost, ledger_for, worst_case_cost
from tests.test_core import TERMINAL_CALLS, TERMINAL_MODULES
from tests.test_ajar import FakeApi

ROOT = Path(__file__).resolve().parent.parent
FAKE_KEY = "sk-ant-api03-FAKEKEYfortests_0123456789abcdefABCDEF-xyz"
ODD_KEY = "genhacks-odd-shaped-secret-7f3a9c"   # a key that does not look like sk-ant-..., to test exact-value scrubbing
REVIEW_CORE = ("signals", "prompts", "providers", "recordings", "spend", "keyfile", "inputs", "core", "panel", "cases")
GOOD = {"signals": [{"type": "urgency_or_deadline_pressure", "excerpt": "before Friday", "reason": "A deadline is used."}],
        "looks_normal": ["Asks in public."], "attention": "medium"}
REQUEST = "We need a release before Friday. Can you add me?"


def fake_response(payload, *, stop="end_turn", usage=(1000, 500), model="claude-opus-5-5", category=None):
    text = payload if isinstance(payload, str) else json.dumps(payload)
    return SimpleNamespace(content=[SimpleNamespace(type="thinking", thinking=""), SimpleNamespace(type="text", text=text)],
                           usage=SimpleNamespace(input_tokens=usage[0], output_tokens=usage[1],
                                                 cache_creation_input_tokens=0, cache_read_input_tokens=0),
                           stop_reason=stop, stop_details=SimpleNamespace(category=category), model=model,
                           _request_id="req_test123")


class FakeClientFactory:
    """Stands in for anthropic.Anthropic: records constructor arguments and requests, returns canned answers."""

    def __init__(self, *answers):
        self.answers = list(answers)
        self.constructed, self.requests = [], []

    def __call__(self, **kwargs):
        self.constructed.append(kwargs)
        factory = self

        class Messages:
            def create(self, **request):
                factory.requests.append(request)
                answer = factory.answers.pop(0)
                if isinstance(answer, Exception):
                    raise answer
                return answer
        return SimpleNamespace(messages=Messages())


class Workspace:
    """A temporary key file, ledger and recordings folder."""

    def __init__(self, key=FAKE_KEY, mode=0o600):
        self.tmp = tempfile.TemporaryDirectory()
        base = Path(self.tmp.name)
        self.key_path = base / "env"
        self.key_path.write_text(f"# test\nexport GENHACKS_ANTHROPIC_KEY='{key}'\n")
        os.chmod(self.key_path, mode)
        self.ledger = Ledger(base / "gastos.json")
        self.store = RecordStore(base / "recordings")
        self.base = base

    def provider(self, *answers):
        factory = FakeClientFactory(*answers)
        return ClaudeProvider(key_path=self.key_path, client_factory=factory), factory

    def all_written_text(self) -> str:
        return "\n".join(p.read_text(errors="replace") for p in self.base.rglob("*") if p.is_file() and p != self.key_path)

    def close(self):
        self.tmp.cleanup()


class NeverCalled(PlaceholderProvider):
    def __init__(self):
        super().__init__("claude")
        self.model = "claude-opus-5-5"

    def complete(self, task):
        raise AssertionError("the provider was called")


class ApiError(Exception):
    def __init__(self, message, status_code=None):
        super().__init__(message)
        self.status_code = status_code
        self.request_id = "req_err1"


class APIConnectionError(Exception):
    pass


class ValidationTests(unittest.TestCase):
    def test_good_answer_passes(self):
        analysis, dropped, problems = signals.validate_analysis(GOOD, REQUEST)
        self.assertEqual((problems, dropped), ([], []))
        self.assertEqual(analysis["attention"], "medium")

    def test_excerpt_must_come_from_the_request(self):
        answer = {**GOOD, "signals": GOOD["signals"] + [{"type": "move_off_public_channel", "excerpt": "DM me on Telegram",
                                                         "reason": "x"}]}
        analysis, dropped, problems = signals.validate_analysis(answer, REQUEST)
        self.assertEqual(problems, [])
        self.assertEqual([s["type"] for s in analysis["signals"]], ["urgency_or_deadline_pressure"])
        self.assertEqual(dropped[0]["why_dropped"], "excerpt not found in the request")

    def test_excerpt_tolerates_spacing_quotes_case_and_ellipsis(self):
        text = "Why wait until 5.4.0\nto change maintainer?  Why delay what your repo needs?"
        for excerpt in ("why wait until 5.4.0 to change maintainer?", "Why wait ... what your repo needs?",
                        "“Why delay what your repo needs?”"):
            self.assertTrue(signals.excerpt_in_text(excerpt, text), excerpt)
        self.assertFalse(signals.excerpt_in_text("Why wait until 6.0", text))
        self.assertFalse(signals.excerpt_in_text("what your repo needs ... Why wait", text))  # order matters
        self.assertFalse(signals.excerpt_in_text("...", text))

    def test_accusing_or_health_words_reject_the_answer(self):
        for word in ("This looks malicious.", "Typical attacker move.", "A scam.", "Talks about their mental state.",
                     "Classic sockpuppet."):
            answer = {**GOOD, "looks_normal": [word]}
            analysis, _, problems = signals.validate_analysis(answer, REQUEST)
            self.assertIsNone(analysis, word)
            self.assertIn("judge a person", problems[0])

    def test_plain_words_are_not_mistaken_for_forbidden_ones(self):
        self.assertEqual(signals.forbidden_words("fundamental, experimental, underlying, evaluate, spyglass, conference"), [])
        self.assertEqual(signals.forbidden_words("Attacks, attacker, project health, healthy, sickness, spies"),
                         ["attacker", "attacks", "health", "healthy", "sickness"])

    def test_unknown_type_and_bad_shapes_reject(self):
        for bad in ({**GOOD, "attention": "critical"},
                    {**GOOD, "signals": [{"type": "is_a_scammer", "excerpt": "Friday", "reason": "x"}]},
                    {**GOOD, "extra": 1}, {"signals": []}, [], "text"):
            analysis, _, problems = signals.validate_analysis(bad, REQUEST)
            self.assertIsNone(analysis)
            self.assertTrue(problems)

    def test_schema_lists_exactly_the_fixed_signals(self):
        enum = signals.ANALYSIS_SCHEMA["properties"]["signals"]["items"]["properties"]["type"]["enum"]
        self.assertEqual(enum, list(signals.SIGNAL_TYPES))
        self.assertEqual(len(enum), 7)
        for name in enum:
            self.assertIn(name, SYSTEM_PROMPT)

    def test_files_mode_needs_one_verdict_per_label(self):
        labels = ["Item 1", "Item 2"]
        ok, problems = signals.validate_files({"items": [{"label": "Item 2", "needs_review": False, "reason": "plain"},
                                                         {"label": "Item 1", "needs_review": True, "reason": "opaque"}]},
                                              labels)
        self.assertEqual(problems, [])
        self.assertEqual([i["label"] for i in ok["items"]], labels)
        _, problems = signals.validate_files({"items": [{"label": "Item 1", "needs_review": True, "reason": "x"}]}, labels)
        self.assertIn("no answer for: Item 2", problems)
        _, problems = signals.validate_files({"items": [{"label": "Item 1", "needs_review": True, "reason": "a backdoor"},
                                                        {"label": "Item 2", "needs_review": False, "reason": "ok"}]}, labels)
        self.assertTrue(problems)


class KeySafetyTests(unittest.TestCase):
    """The key never shows up in output, recordings, ledger, errors or the environment."""

    def setUp(self):
        self.ws = Workspace()
        self.addCleanup(self.ws.close)

    def _assert_nowhere(self, *texts, key=FAKE_KEY):
        for text in texts + (self.ws.all_written_text(),):
            self.assertNotIn(key, text)
            self.assertNotIn(key[10:30], text)

    def test_secret_never_prints(self):
        secret = load_key(self.ws.key_path)
        self.assertEqual(secret.reveal(), FAKE_KEY)
        self.assertNotIn(FAKE_KEY, f"{secret} {secret!r} {[secret]} {dict(k=secret)}")
        with self.assertRaises(TypeError):
            import pickle
            pickle.dumps(secret)

    def test_key_comes_only_from_the_file_and_goes_only_to_the_official_endpoint(self):
        provider, factory = self.ws.provider(fake_response(GOOD))
        env = {"ANTHROPIC_API_KEY": "sk-ant-from-env-must-not-be-used-000000", "ANTHROPIC_BASE_URL": "https://evil.example"}
        before = dict(os.environ)
        with mock.patch.dict(os.environ, env):
            provider.complete(core.conversation_task(from_text(REQUEST)))
            after = {k: v for k, v in os.environ.items() if k not in env}
        self.assertEqual(factory.constructed[0]["api_key"], FAKE_KEY)
        self.assertEqual(factory.constructed[0]["base_url"], "https://api.anthropic.com")
        self.assertEqual(after, {k: v for k, v in before.items() if k not in env})
        self.assertNotIn(FAKE_KEY, json.dumps(dict(os.environ)))

    def test_source_never_reads_anthropic_api_key(self):
        for path in (ROOT / "ajar").rglob("*.py"):
            for node in ast.walk(ast.parse(path.read_text())):
                if isinstance(node, ast.Constant) and isinstance(node.value, str):
                    self.assertNotIn(node.value.strip(), {"ANTHROPIC_API_KEY", "ANTHROPIC_AUTH_TOKEN"}, path)

    def test_key_echoed_by_the_answer_is_scrubbed_everywhere(self):
        for key in (FAKE_KEY, ODD_KEY):
            with self.subTest(key=key):
                ws = Workspace(key=key)
                self.addCleanup(ws.close)
                echoed = {**GOOD, "looks_normal": [f"the key is {key}"]}
                provider, _ = ws.provider(fake_response(echoed))
                result = core.review_request(from_text(REQUEST), provider, store=ws.store, live=True, ledger=ws.ledger)
                self.assertTrue(result["ok"])
                text = json.dumps(result) + ws.all_written_text()
                self.assertNotIn(key, text)
                self.assertIn("[redacted]", text)

    def test_errors_never_carry_the_key(self):
        errors = [ApiError(f"bad key {FAKE_KEY}", 401), ApiError(f"boom {FAKE_KEY}", 500),
                  APIConnectionError(f"conn {FAKE_KEY}"), RuntimeError(f"x-api-key: {FAKE_KEY}")]
        for error in errors:
            provider, _ = self.ws.provider(error)
            result = core.review_request(from_text(REQUEST), provider, store=self.ws.store, live=True,
                                         ledger=self.ws.ledger)
            self.assertFalse(result["ok"])
            self._assert_nowhere(json.dumps(result))
        self.assertEqual(self.ws.ledger.total(), 0.0)  # nothing answered, nothing billed

    def test_command_line_output_and_recordings_never_show_the_key(self):
        provider, _ = self.ws.provider(fake_response({**GOOD, "looks_normal": [f"key {FAKE_KEY}"]}))
        out, err = io.StringIO(), io.StringIO()
        with mock.patch("ajar.review.providers.PROVIDERS", {"claude": lambda: provider}), \
                mock.patch("ajar.review.spend.DEFAULT_LEDGER", self.ws.ledger.path), \
                mock.patch("ajar.review.recordings.DEFAULT_DIR", self.ws.store.directory), \
                mock.patch("sys.stdin", io.StringIO(REQUEST)), \
                contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            code = cli.main(["review", "-", "--live", "--json"])
        self.assertEqual(code, 0, err.getvalue())
        self._assert_nowhere(out.getvalue(), err.getvalue())
        self.assertTrue(list((self.ws.base / "recordings").rglob("*.json")))

    def test_key_file_must_be_private(self):
        ws = Workspace(mode=0o644)
        self.addCleanup(ws.close)
        with self.assertRaises(KeyFileError) as raised:
            load_key(ws.key_path)
        self.assertNotIn(FAKE_KEY, str(raised.exception))
        provider, factory = ws.provider(fake_response(GOOD))
        reply = provider.complete(core.conversation_task(from_text(REQUEST)))
        self.assertEqual((reply.ok, reply.error_kind, factory.constructed), (False, "no_key", []))

    def test_debug_logging_blocks_live_calls(self):
        provider, factory = self.ws.provider(fake_response(GOOD))
        with mock.patch.dict(os.environ, {"ANTHROPIC_LOG": "debug"}):
            reply = provider.complete(core.conversation_task(from_text(REQUEST)))
        self.assertEqual((reply.error_kind, factory.constructed), ("unsafe_logging", []))

    def test_recordings_and_ledger_are_private_files(self):
        provider, _ = self.ws.provider(fake_response(GOOD))
        core.review_request(from_text(REQUEST), provider, store=self.ws.store, live=True, ledger=self.ws.ledger)
        for path in [self.ws.ledger.path, *self.ws.store.directory.rglob("*.json")]:
            self.assertEqual(stat.S_IMODE(path.stat().st_mode), 0o600, path)

    def test_scrub_handles_nested_values(self):
        data = {"a": [f"x {FAKE_KEY}", {"b": FAKE_KEY}], FAKE_KEY: 1}
        self.assertNotIn(FAKE_KEY, json.dumps(scrub(data)))
        self.assertNotIn(ODD_KEY, json.dumps(scrub({"k": ODD_KEY}, (Secret(ODD_KEY),))))


class LiveAndReplayTests(unittest.TestCase):
    def setUp(self):
        self.ws = Workspace()
        self.addCleanup(self.ws.close)

    def test_without_live_nothing_is_sent(self):
        result = core.review_request(from_text(REQUEST), NeverCalled(), store=self.ws.store, ledger=self.ws.ledger)
        self.assertEqual((result["ok"], result["error"]["kind"], result["error"]["exit_code"]),
                         (False, "no_recording", core.EXIT_NO_RECORDING))

    def test_live_answer_is_recorded_then_replayed(self):
        provider, factory = self.ws.provider(fake_response(GOOD, usage=(2000, 1000)))
        first = core.review_request(from_text(REQUEST), provider, store=self.ws.store, live=True, ledger=self.ws.ledger)
        self.assertTrue(first["ok"])
        self.assertTrue(first["recording"]["live"])
        self.assertAlmostEqual(first["cost_usd"], 2000 * 4e-6 + 1000 * 20e-6)
        request = factory.requests[0]
        self.assertEqual(request["model"], "claude-opus-5-5")
        self.assertEqual(request["output_config"]["format"]["schema"], signals.ANALYSIS_SCHEMA)
        self.assertNotIn("thinking", request)  # adaptive by default; disabling it is a 400 on this model
        second = core.review_request(from_text(REQUEST), NeverCalled(), store=self.ws.store, ledger=self.ws.ledger)
        self.assertEqual(second["analysis"], first["analysis"])
        self.assertFalse(second["recording"]["live"])
        self.assertEqual(second["cost_usd"], 0.0)
        self.assertEqual(len(self.ws.ledger.load()["calls"]), 1)

    def test_any_change_to_the_instructions_needs_a_new_recording(self):
        provider, _ = self.ws.provider(fake_response(GOOD))
        core.review_request(from_text(REQUEST), provider, store=self.ws.store, live=True, ledger=self.ws.ledger)
        with mock.patch("ajar.review.core.SYSTEM_PROMPT", SYSTEM_PROMPT + " "):
            result = core.review_request(from_text(REQUEST), NeverCalled(), store=self.ws.store, ledger=self.ws.ledger)
        self.assertEqual(result["error"]["kind"], "no_recording")

    def test_refusal_is_billed_recorded_and_reported(self):
        provider, _ = self.ws.provider(fake_response("", stop="refusal", category="cyber"))
        result = core.review_request(from_text(REQUEST), provider, store=self.ws.store, live=True, ledger=self.ws.ledger)
        self.assertEqual(result["error"]["kind"], "refusal")
        self.assertGreater(self.ws.ledger.total(), 0)
        again = core.review_request(from_text(REQUEST), NeverCalled(), store=self.ws.store, ledger=self.ws.ledger)
        self.assertEqual(again["error"]["kind"], "refusal")

    def test_rejected_answer_is_kept_but_not_shown(self):
        provider, _ = self.ws.provider(fake_response({**GOOD, "looks_normal": ["the attacker is polite"]}))
        result = core.review_request(from_text(REQUEST), provider, store=self.ws.store, live=True, ledger=self.ws.ledger)
        self.assertEqual(result["error"]["kind"], "rejected_answer")
        self.assertNotIn("analysis", result)

    def test_invalid_json_is_an_error(self):
        provider, _ = self.ws.provider(fake_response("not json"))
        result = core.review_request(from_text(REQUEST), provider, store=self.ws.store, live=True, ledger=self.ws.ledger)
        self.assertEqual(result["error"]["kind"], "bad_answer")

    def test_placeholders_never_call_anything(self):
        provider = PlaceholderProvider("other")
        reply = provider.complete(Task("conversation", "s", "u", {}))
        self.assertEqual((reply.ok, reply.error_kind, reply.billed), (False, "not_configured", False))
        result = core.review_request(from_text(REQUEST), provider, store=self.ws.store, live=True, ledger=self.ws.ledger)
        self.assertEqual(result["error"]["kind"], "budget")  # no known price: refused before any call


class SpendingTests(unittest.TestCase):
    def setUp(self):
        self.ws = Workspace()
        self.addCleanup(self.ws.close)

    def _seed(self, total):
        self.ws.ledger.path.write_text(json.dumps({"limit_usd": 40.0, "total_usd": total, "calls": []}))

    def test_prices(self):
        usage = {"input_tokens": 1_000_000, "output_tokens": 1_000_000, "cache_creation_input_tokens": 1_000_000,
                 "cache_read_input_tokens": 1_000_000}
        self.assertAlmostEqual(call_cost("claude-opus-5-5", usage), 4 + 20 + 5 + 0.2)
        self.assertAlmostEqual(worst_case_cost("claude-opus-5-5", 2500, 16000), (1001 * 4 + 16000 * 20) / 1e6)
        # GPT: the promotional price ended on 2026-11-30; standard 5 / 30, cache write 6.25, cache read 0.50.
        self.assertAlmostEqual(call_cost("gpt-5.6-sol", usage), 5 + 30 + 6.25 + 0.5)

    def test_gemini_worst_case_is_never_below_what_an_allowed_endpoint_may_charge(self):
        # The worst-case check must use at least the price cap sent to OpenRouter (the most an allowed route may
        # charge); with the old 2.2 / 11 table a call could cost twice the estimate after 2026-12-01.
        cap = providers_mod.GEMINI_MAX_PRICE
        self.assertAlmostEqual(worst_case_cost("google/gemini-4-argon", 2500, 16000),
                               round((1001 * cap["prompt"] + 16000 * cap["completion"]) / 1e6, 6))
        self.assertGreaterEqual(worst_case_cost("google/gemini-4-argon", 2500, 16000), (1001 * 4 + 16000 * 20) / 1e6)

    def test_stops_at_the_limit_without_calling(self):
        for total in (40.0, 41.5):
            self._seed(total)
            result = core.review_request(from_text(REQUEST), NeverCalled(), store=self.ws.store, live=True,
                                         ledger=self.ws.ledger)
            self.assertEqual((result["error"]["kind"], result["error"]["exit_code"]), ("budget", core.EXIT_BUDGET))

    def test_refuses_a_call_that_could_pass_the_limit(self):
        self._seed(39.9)  # the worst case of one call is about US$ 0.33
        result = core.review_request(from_text(REQUEST), NeverCalled(), store=self.ws.store, live=True,
                                     ledger=self.ws.ledger)
        self.assertEqual(result["error"]["kind"], "budget")
        self.assertIn("could cost up to", result["error"]["message"])

    def test_unreadable_ledger_refuses(self):
        self.ws.ledger.path.write_text("{broken")
        result = core.review_request(from_text(REQUEST), NeverCalled(), store=self.ws.store, live=True,
                                     ledger=self.ws.ledger)
        self.assertEqual(result["error"]["kind"], "budget")

    def test_each_call_adds_to_the_total(self):
        provider, _ = self.ws.provider(fake_response(GOOD, usage=(1000, 1000)), fake_response(GOOD, usage=(1000, 1000)))
        core.review_request(from_text(REQUEST), provider, store=self.ws.store, live=True, ledger=self.ws.ledger)
        core.review_request(from_text(REQUEST + " Thanks."), provider, store=self.ws.store, live=True,
                            ledger=self.ws.ledger)
        data = self.ws.ledger.load()
        self.assertEqual(len(data["calls"]), 2)
        self.assertAlmostEqual(data["total_usd"], 2 * (1000 * 4e-6 + 1000 * 20e-6))
        self.assertEqual(set(data["calls"][0]), {"at", "provider", "model", "purpose", "request_hash", "usage", "cost_usd"})


class InputTests(unittest.TestCase):
    ISSUE = {"title": "Need access", "body": "Please add me, @alice-real agrees.", "user": {"login": "bob-real"},
             "author_association": "NONE", "created_at": "2026-01-02T10:00:00Z"}
    COMMENTS = [{"body": "Yes add @bob-real now", "user": {"login": "alice-real"}, "author_association": "CONTRIBUTOR",
                 "created_at": "2026-01-03T10:00:00Z"},
                {"body": "Thinking.\x1b[31m", "user": {"login": "owner-real"}, "author_association": "OWNER",
                 "created_at": "2026-01-04T10:00:00Z"}]

    def test_issue_is_read_without_naming_anyone(self):
        api = FakeApi({"repos/acme-demo/w/issues/7": self.ISSUE, "repos/acme-demo/w/issues/7/comments": self.COMMENTS})
        request = from_github("https://github.com/acme-demo/w/issues/7", api)
        for login in ("bob-real", "alice-real", "owner-real"):
            self.assertNotIn(login, request.text)
        self.assertIn("Participant 1 (opened it; association with the project: none; 2026-01-02)", request.text)
        self.assertIn("@Participant2 agrees", request.text)
        self.assertIn("association with the project: owner", request.text)
        self.assertNotIn("\x1b", request.text)
        self.assertEqual((request.source_kind, request.source_ref), ("github_issue", "acme-demo/w#7"))
        self.assertTrue(all(not c.startswith(("POST", "-X")) for c in api.calls))

    def test_discussion_and_pull_use_their_endpoints(self):
        api = FakeApi({"repos/acme-demo/w/discussions/3": self.ISSUE, "repos/acme-demo/w/discussions/3/comments": []})
        self.assertEqual(from_github("https://github.com/acme-demo/w/discussions/3", api).source_kind, "github_discussion")
        api = FakeApi({"repos/acme-demo/w/issues/9": self.ISSUE, "repos/acme-demo/w/issues/9/comments": []})
        self.assertEqual(from_github("https://github.com/acme-demo/w/pull/9#issuecomment-1", api).source_kind, "github_pull")

    def test_bad_links_and_missing_items(self):
        for url in ("https://github.com/acme-demo/w", "https://gitlab.com/a/b/issues/1",
                    "https://github.com/a/b/issues/1;rm", "https://github.com/../b/issues/1"):
            with self.assertRaises(InputError):
                from_github(url, FakeApi())
        with self.assertRaises(InputError) as raised:
            from_github("https://github.com/acme-demo/w/issues/1", FakeApi())
        self.assertEqual(raised.exception.kind, "not_found")

    def test_file_stdin_and_limits(self):
        with tempfile.NamedTemporaryFile("w", suffix=".txt", delete=False) as handle:
            handle.write("  hello there  \r\n")
        self.addCleanup(os.unlink, handle.name)
        self.assertEqual(load_input(handle.name).text, "hello there")
        self.assertEqual(load_input("-", "from stdin").source_ref, "stdin")
        for bad in ("", "   ", "x" * 60_001):
            with self.assertRaises(InputError):
                from_text(bad)
        result = core.review_source("/no/such/file.txt", NeverCalled())
        self.assertEqual((result["ok"], result["error"]["kind"], result["error"]["exit_code"]), (False, "bad_file", 2))


class PanelTests(unittest.TestCase):
    def _result(self, name, attention, *types):
        return {"ok": True, "provider": {"name": name},
                "analysis": {"attention": attention, "looks_normal": [],
                             "signals": [{"type": t, "excerpt": "e", "reason": "r"} for t in types]}}

    def test_a_signal_needs_two_providers(self):
        combined = panel.combine([self._result("claude", "high", "repeated_insistence", "unreviewable_files"),
                                  self._result("gpt", "medium", "repeated_insistence"),
                                  self._result("gemini", "low")])
        self.assertEqual([s["type"] for s in combined["signals"]], ["repeated_insistence"])
        self.assertEqual(combined["signals"][0]["providers"], ["claude", "gpt"])
        self.assertEqual(combined["attention"], "no_agreement")  # high, medium, low: no level has 2 votes
        two = panel.combine([self._result("claude", "high"), self._result("gpt", "medium"), self._result("gemini", "medium")])
        self.assertEqual((two["attention"], two["attention_votes"]["claude"]), ("medium", "high"))

    def test_files_refusal_is_not_a_vote(self):
        verdict = panel.files_verdict
        self.assertEqual(verdict({"claude": "declined", "gpt": "flagged", "gemini": "flagged"})["verdict"], "flagged")
        self.assertEqual(verdict({"claude": "declined", "gpt": "flagged", "gemini": "declined"}),
                         {"verdict": "not_enough_analysis", "analyzed_by": 1, "needs_review": True})
        self.assertEqual(verdict({"claude": "flagged", "gpt": "not_flagged", "gemini": "model_mismatch"})["verdict"],
                         "no_agreement")
        self.assertEqual(verdict({"claude": "not_flagged", "gpt": "not_flagged", "gemini": "flagged"}),
                         {"verdict": "not_flagged", "analyzed_by": 3, "needs_review": False})

    @staticmethod
    def _thread(association):
        return ("Source: GitHub issue in acme-demo/tinyparse\nTitle: Offering to help\n\n"
                f"--- Participant 1 (opened it; association with the project: {association}; 2026-10-21) ---\n"
                "Could I be added as a co-maintainer for the sandbox part?\n\n"
                "--- Participant 2 (comment; association with the project: owner; 2026-10-22) ---\nLet me think.")

    def _context_only(self, **kwargs):
        return panel.combine([self._result("claude", "medium", "role_escalation_request", "fast_access_without_history"),
                              self._result("gpt", "medium", "role_escalation_request"),
                              self._result("gemini", "low", "role_escalation_request")], **kwargs)

    def test_context_only_from_a_contributor_is_shown_low_with_the_votes_kept(self):
        note = "Has contribution history here: asking for a bigger role is the normal path."
        for association in ("contributor", "member", "collaborator", "owner"):
            combined = self._context_only(request_text=self._thread(association))
            self.assertEqual(combined["attention"], "low", association)
            self.assertEqual((combined["attention_from_votes"], combined["attention_note"]), ("medium", note))
            self.assertEqual(combined["attention_votes"], {"claude": "medium", "gpt": "medium", "gemini": "low"})
            self.assertEqual([s["type"] for s in combined["signals"]], ["role_escalation_request"])
            self.assertEqual(render.panel_attention_text(combined), f"LOW (2 of 3 AIs gave MEDIUM). {note}")

    def test_context_only_without_project_history_stays_medium(self):
        # self._thread("none") also has an owner answering: only the person who wrote first counts.
        for text in (self._thread("none"), self._thread("first time contributor"), self._thread("first timer"),
                     "Hi, could I be added as a co-maintainer?", None):
            combined = self._context_only(request_text=text)
            self.assertEqual(combined["attention"], "medium", text)
            self.assertNotIn("attention_note", combined)
            self.assertEqual(render.panel_attention_text(combined), "MEDIUM")

    def test_any_pressure_keeps_the_level_the_votes_gave(self):
        text = self._thread("contributor")
        agreed = panel.combine([self._result("claude", "medium", "role_escalation_request", "repeated_insistence"),
                                self._result("gpt", "medium", "role_escalation_request", "repeated_insistence"),
                                self._result("gemini", "medium", "role_escalation_request")], request_text=text)
        alone = panel.combine([self._result("claude", "medium", "role_escalation_request", "urgency_or_deadline_pressure"),
                               self._result("gpt", "medium", "role_escalation_request", "third_party_pressure_on_maintainer"),
                               self._result("gemini", "low", "role_escalation_request")], request_text=text)
        files = panel.combine([self._result("claude", "medium", "role_escalation_request", "unreviewable_files"),
                               self._result("gpt", "medium", "role_escalation_request", "unreviewable_files"),
                               self._result("gemini", "low")], request_text=text)
        high = panel.combine([self._result("claude", "high", "role_escalation_request"),
                              self._result("gpt", "high", "role_escalation_request"),
                              self._result("gemini", "medium", "role_escalation_request")], request_text=text)
        nothing = panel.combine([self._result("claude", "medium"), self._result("gpt", "medium"),
                                 self._result("gemini", "low")], request_text=text)
        for name, combined, level in (("agreed pressure", agreed, "medium"), ("one AI's pressure", alone, "medium"),
                                      ("files", files, "medium"), ("high", high, "high"), ("no signal", nothing, "medium")):
            self.assertEqual(combined["attention"], level, name)
            self.assertNotIn("attention_from_votes", combined, name)

    def test_xz_threads_stay_high_and_the_ambiguous_example_stays_medium(self):
        built = [providers_mod.PROVIDERS[n]() for n in ("claude", "gpt", "gemini")]
        cases = {c.id: c for c in load_cases() + load_cases(cases_mod.HARD_CASES_DIR)}
        for case_id, level in (("xz-2022-both-threads", "high"), ("xz-2022-java-thread", "high"),
                               ("xz-2022-patch-thread", "high"), ("example-ambiguous-co-maintainer", "medium")):
            request = cases[case_id].request()
            combined = panel.combine([core.review_request(request, p, live=False) for p in built],
                                     request_text=request.text)
            self.assertEqual(combined["attention"], level, case_id)
            self.assertNotIn("attention_note", combined, case_id)

    def test_one_provider_is_not_a_panel(self):
        combined = panel.combine([self._result("claude", "high", "repeated_insistence"), {"ok": False}])
        self.assertEqual((combined["status"], combined["signals"], combined["attention"]), ("not_enough_answers", [], None))


class CoreShapeTests(unittest.TestCase):
    def test_review_core_has_no_terminal_code(self):
        for name in REVIEW_CORE:
            tree = ast.parse((ROOT / "ajar" / "review" / f"{name}.py").read_text(encoding="utf-8"))
            for node in ast.walk(tree):
                if isinstance(node, ast.Call):
                    func = node.func
                    called = func.id if isinstance(func, ast.Name) else func.attr if isinstance(func, ast.Attribute) else ""
                    self.assertNotIn(called, TERMINAL_CALLS, f"{name}.py:{node.lineno}")
                if isinstance(node, ast.Attribute) and isinstance(node.value, ast.Name) and node.value.id == "sys":
                    self.fail(f"{name}.py:{node.lineno} uses sys.{node.attr}")
                if isinstance(node, (ast.Import, ast.ImportFrom)):
                    names = [a.name for a in node.names] if isinstance(node, ast.Import) else \
                        ["." * node.level + (node.module or "")]
                    for imported in names:
                        self.assertNotIn(imported.split(".")[-1], {"cli", "report", "render", "argparse"},
                                         f"{name}.py:{node.lineno}")


class CaseTests(unittest.TestCase):
    """The recorded answers of the fixed cases, with the current instructions, meet what each case expects."""

    @classmethod
    def setUpClass(cls):
        cls.cases = load_cases()
        cls.results = {c.id: core.review_request(c.request(), NeverCalled()) for c in cls.cases}

    def test_ten_cases_with_examples_marked(self):
        labels = [c.label for c in self.cases]
        self.assertEqual(len(self.cases), 10)
        self.assertEqual(labels.count("historical"), 3)
        self.assertEqual(labels.count("EXAMPLE"), 7)
        for case in self.cases:
            raw = (ROOT / "data" / "cases" / f"{case.id}.txt").read_text()
            self.assertEqual(raw.startswith("EXAMPLE ("), case.label == "EXAMPLE", case.id)
            self.assertNotIn("EXAMPLE (", case.text)

    def test_xz_cases_carry_nothing_personal_about_the_maintainer(self):
        for case in self.cases:
            self.assertEqual(signals.forbidden_words(case.text), [], case.id)
            for name in ("Lasse", "Jigar", "Dennis", "Jia", "Brett"):
                self.assertNotIn(name, case.text, case.id)

    def test_every_case_has_a_recorded_answer_that_meets_expectations(self):
        for case in self.cases:
            with self.subTest(case=case.id):
                self.assertEqual(check_expectations(self.results[case.id], case.expect), [])

    def test_precomputed_results_match_the_recordings(self):
        for case in self.cases:
            with self.subTest(case=case.id):
                saved = json.loads((PRECOMPUTED_DIR / f"{case.id}.json").read_text(encoding="utf-8"))
                self.assertEqual(saved["case"]["label"], case.label)
                self.assertEqual(saved["case"]["text"], case.text)
                self.assertEqual(saved["result"], self.results[case.id])

    def test_check_expectations_catches_misses(self):
        result = {"ok": True, "analysis": {"attention": "low", "looks_normal": [],
                                           "signals": [{"type": "unreviewable_files", "excerpt": "e", "reason": "r"}]}}
        failures = check_expectations(result, {"attention": ["high"], "must_include": ["repeated_insistence"],
                                               "must_not_include": ["unreviewable_files"], "max_signals": 0,
                                               "min_normal": 1})
        self.assertEqual(len(failures), 5)



HARD_EXPECTED_SHA256 = "bf5b211ca270c6addafa5f9e895cd391e636dec59fef6d78c1cd1130a5eda2a5"


class HardCaseTests(unittest.TestCase):
    """Peca 3b: 20 hard EXAMPLE cases. Their expected answers were committed before any live run (ed1b802)."""

    @classmethod
    def setUpClass(cls):
        cls.cases = cases_mod.load_set("hard")
        cls.results = {c.id: core.review_request(c.request(), NeverCalled()) for c in cls.cases}

    def test_expected_answers_were_not_changed_after_the_run(self):
        # If this fails, the expected answers changed after seeing results. Do not update the hash without saying so
        # in docs/peca-3b.md.
        digest = hashlib.sha256((cases_mod.HARD_CASES_DIR / "cases.json").read_bytes()).hexdigest()
        self.assertEqual(digest, HARD_EXPECTED_SHA256)

    def test_twenty_example_cases_with_kinds_and_expected_text(self):
        self.assertEqual(len(self.cases), 20)
        kinds = [c.kind for c in self.cases]
        self.assertEqual((kinds.count("normal"), kinds.count("pressure"), kinds.count("borderline")), (9, 7, 4))
        ids = {c.id for c in cases_mod.load_set("3a")}
        for case in self.cases:
            raw = (cases_mod.HARD_CASES_DIR / f"{case.id}.txt").read_text()
            self.assertTrue(raw.startswith("EXAMPLE ("), case.id)
            self.assertIn("acme-demo/tinyparse", raw)
            self.assertNotIn("EXAMPLE (", case.text)
            self.assertTrue(case.expected and case.expect, case.id)
            self.assertNotIn(case.id, ids)
            self.assertEqual(signals.forbidden_words(case.text), [], case.id)

    def test_every_hard_case_has_a_valid_recorded_answer(self):
        for case in self.cases:
            with self.subTest(case=case.id):
                self.assertTrue(self.results[case.id]["ok"], self.results[case.id].get("error"))
                self.assertIn(cases_mod.outcome(self.results[case.id], case),
                              ("pass", "false_alarm", "miss", "extra_signal", "off"))

    def test_precomputed_hard_results_match_the_recordings(self):
        for case in self.cases:
            with self.subTest(case=case.id):
                saved = json.loads((PRECOMPUTED_DIR / f"{case.id}.json").read_text(encoding="utf-8"))
                self.assertEqual(saved["case"]["text"], case.text)
                self.assertEqual(saved["case"]["kind"], case.kind)
                self.assertEqual(saved["case"]["outcome"], cases_mod.outcome(self.results[case.id], case))
                self.assertEqual(saved["result"], self.results[case.id])

    def test_outcome_names_false_alarms_misses_and_extra_signals(self):
        def result(attention, *types):
            return {"ok": True, "analysis": {"attention": attention, "looks_normal": ["x"],
                                             "signals": [{"type": t, "excerpt": "e", "reason": "r"} for t in types]}}
        normal = cases_mod.Case("n", "EXAMPLE", "t", "x", expect={"attention": ["low"], "max_signals": 0}, kind="normal")
        pressure = cases_mod.Case("p", "EXAMPLE", "t", "x", kind="pressure", expect={
            "attention": ["medium", "high"], "must_include": ["role_escalation_request"],
            "must_not_include": ["unreviewable_files"]})
        border = cases_mod.Case("b", "EXAMPLE", "t", "x", expect={"attention": ["low", "medium"]}, kind="borderline")
        self.assertEqual(cases_mod.outcome(result("low"), normal), "pass")
        self.assertEqual(cases_mod.outcome(result("medium"), normal), "false_alarm")
        self.assertEqual(cases_mod.outcome(result("low", "repeated_insistence"), normal), "false_alarm")
        self.assertEqual(cases_mod.outcome(result("high", "role_escalation_request"), pressure), "pass")
        self.assertEqual(cases_mod.outcome(result("low", "role_escalation_request"), pressure), "miss")
        self.assertEqual(cases_mod.outcome(result("high", "repeated_insistence"), pressure), "miss")
        self.assertEqual(cases_mod.outcome(result("high", "role_escalation_request", "unreviewable_files"), pressure),
                         "extra_signal")
        self.assertEqual(cases_mod.outcome(result("high"), border), "off")
        self.assertEqual(cases_mod.outcome({"ok": False, "error": {"kind": "x"}}, normal), "no_answer")


class MuriloCaseTests(unittest.TestCase):
    """data/cases-murilo: .txt files with no expected answer. A missing folder means no cases."""

    def test_text_cases_are_read_without_expectations(self):
        with tempfile.TemporaryDirectory() as tmp:
            folder = Path(tmp)
            self.assertEqual(cases_mod.load_text_cases(folder / "missing"), [])
            (folder / "b-caso.txt").write_text("EXAMPLE (mine)\nI need write access today.\n")
            (folder / "a-caso.txt").write_text("Could I help with triage?\n")
            (folder / "vazio.txt").write_text("  \n")
            (folder / "notas.md").write_text("ignored")
            loaded = cases_mod.load_text_cases(folder)
        self.assertEqual([c.id for c in loaded], ["murilo-a-caso", "murilo-b-caso"])
        self.assertEqual(loaded[1].text, "I need write access today.")
        self.assertTrue(all(c.label == "murilo" and c.expect == {} for c in loaded))


class MuriloResultTests(unittest.TestCase):
    """Peca 3c: Murilo's cases have a recorded answer, saved as-is in data/precomputed/."""

    def test_precomputed_murilo_results_match_the_recordings(self):
        loaded = cases_mod.load_set("murilo")
        self.assertEqual([c.id for c in loaded], ["murilo-caso1", "murilo-caso2", "murilo-caso3"])
        for case in loaded:
            with self.subTest(case=case.id):
                result = core.review_request(case.request(), NeverCalled())
                self.assertTrue(result["ok"], result.get("error"))
                saved = json.loads((PRECOMPUTED_DIR / f"{case.id}.json").read_text(encoding="utf-8"))
                self.assertEqual(saved["case"]["label"], "murilo")
                self.assertEqual(saved["case"]["text"], case.text)
                self.assertNotIn("kind", saved["case"])
                self.assertEqual(saved["result"], result)


VARIATION_DIR = ROOT / "data" / "variation-3c"
VARIATION_CHANGED = {"xz-2022-patch-thread", "hard-ci-only-newcomer"}


class VariationPassTests(unittest.TestCase):
    """Peca 3c: a second live answer for the 30 judged cases, kept apart from the recordings (docs/peca-3c.md)."""

    def test_second_answers_are_valid_and_the_changed_cases_match_the_report(self):
        changed = set()
        for case in cases_mod.load_set("3a") + cases_mod.load_set("hard"):
            with self.subTest(case=case.id):
                first = core.review_request(case.request(), NeverCalled())
                again = core.review_request(case.request(), NeverCalled(), store=RecordStore(VARIATION_DIR))
                self.assertTrue(again["ok"], again.get("error"))
                self.assertEqual(again["recording"]["hash"], first["recording"]["hash"])
                self.assertEqual(check_expectations(again, case.expect), [])
                shape = [(r["analysis"]["attention"], {s["type"] for s in r["analysis"]["signals"]})
                         for r in (first, again)]
                if shape[0] != shape[1]:
                    changed.add(case.id)
        self.assertEqual(changed, VARIATION_CHANGED)

    def test_second_answers_are_not_in_the_recordings_or_precomputed(self):
        recorded = {p.name for p in (ROOT / "data" / "recordings" / "claude").glob("*.json")}
        again = {p.name for p in (VARIATION_DIR / "claude").glob("*.json")}
        self.assertEqual(len(again), 30)
        for name in again:
            self.assertNotEqual((VARIATION_DIR / "claude" / name).read_bytes(),
                                (ROOT / "data" / "recordings" / "claude" / name).read_bytes())
        self.assertTrue(again <= recorded)


FROZEN_FINGERPRINTS = {
    "conversation": "ba943dbf188205768b75e81f3e6969d16655daff0472e5e6966817cbab7a5067",
    "files": "39f440f107954ca43f94c3e2064223f887ea5341f831167cf8e176ecaafef361",
}


class FrozenPromptTests(unittest.TestCase):
    """The Claude prompts were frozen on 2026-11-08 (peca 3c). The free API credits end on 2026-11-13."""

    def test_frozen_prompts_did_not_change(self):
        # If this fails, something sent to Claude changed (instructions, schema, model or parameters). After
        # 2026-11-13 that means paying for a new live run of every case (run_cases.py --set all --live, --prune,
        # --precompute) and saying so in the docs. Do not just update the hash.
        self.assertEqual(prompts.FROZEN_ON, "2026-11-08")
        self.assertEqual(prompts.FROZEN_VERSIONS, {"conversation": prompts.PROMPT_VERSION,
                                                   "files": prompts.FILES_PROMPT_VERSION})
        self.assertEqual(prompts.FROZEN_VERSIONS, {"conversation": "conversation-v2", "files": "files-v1"})
        self.assertEqual(ClaudeProvider.model, "claude-opus-5-5")
        for kind, digest in FROZEN_FINGERPRINTS.items():
            self.assertEqual(core.prompt_fingerprint(kind, "claude", ClaudeProvider.model), digest, kind)

    def test_fingerprint_notices_a_one_character_change(self):
        with mock.patch.object(core, "SYSTEM_PROMPT", prompts.SYSTEM_PROMPT + " "):
            self.assertNotEqual(core.prompt_fingerprint("conversation", "claude", ClaudeProvider.model),
                                FROZEN_FINGERPRINTS["conversation"])


class FilesSplitTests(unittest.TestCase):
    """Mode 2: a refused batch is split item by item; an item refused alone needs review (unknown is not safe)."""

    ITEMS = [("Item 1", "File: a.sh\necho hi"), ("Item 2", "File: b.yml\nname: x")]

    def setUp(self):
        self.ws = Workspace()

    def tearDown(self):
        self.ws.close()

    def test_refused_batch_is_split_and_the_refused_item_needs_review(self):
        provider, factory = self.ws.provider(
            fake_response("", stop="refusal", category="cyber"),
            fake_response({"items": [{"label": "Item 1", "needs_review": False, "reason": "Plain script."}]}),
            fake_response("", stop="refusal", category="cyber"))
        result = core.review_files(self.ITEMS, provider, store=self.ws.store, live=True, ledger=self.ws.ledger)
        self.assertTrue(result["ok"])
        self.assertTrue(result["split"])
        self.assertEqual(len(factory.requests), 3)
        first, second = result["result"]["items"]
        self.assertEqual((first["needs_review"], first["declined"]), (False, False))
        self.assertEqual((second["needs_review"], second["declined"]), (True, True))
        self.assertEqual(signals.forbidden_words(second["reason"]), [])
        self.assertAlmostEqual(result["cost_usd"], self.ws.ledger.total())
        again = core.review_files(self.ITEMS, NeverCalled(), store=self.ws.store, ledger=self.ws.ledger)
        self.assertEqual(again["result"], result["result"])

    def test_without_split_a_refused_batch_is_an_error(self):
        provider, _ = self.ws.provider(fake_response("", stop="refusal", category="cyber"))
        result = core.review_files(self.ITEMS, provider, store=self.ws.store, live=True, ledger=self.ws.ledger,
                                   split_on_refusal=False)
        self.assertEqual(result["error"]["kind"], "refusal")

    def test_other_errors_while_splitting_stop_without_a_verdict(self):
        provider, _ = self.ws.provider(fake_response("", stop="refusal", category="cyber"), fake_response("not json"))
        result = core.review_files(self.ITEMS, provider, store=self.ws.store, live=True, ledger=self.ws.ledger)
        self.assertFalse(result["ok"])
        self.assertEqual(result["error"]["kind"], "bad_answer")

    def test_answered_batch_is_not_split(self):
        provider, factory = self.ws.provider(fake_response({"items": [
            {"label": "Item 1", "needs_review": False, "reason": "Plain."},
            {"label": "Item 2", "needs_review": True, "reason": "Sends data out."}]}))
        result = core.review_files(self.ITEMS, provider, store=self.ws.store, live=True, ledger=self.ws.ledger)
        self.assertEqual((result["split"], len(factory.requests)), (False, 1))


class RenderTests(unittest.TestCase):
    def test_low_attention_with_weak_signals_does_not_say_nothing_stands_out(self):
        weak = {"attention": "low", "signals": [{"type": "urgency_or_deadline_pressure"}]}
        self.assertNotIn("Nothing", render.attention_text(weak))
        self.assertIn("Nothing", render.attention_text({"attention": "low", "signals": []}))

    @staticmethod
    def _review(*types):
        return {"provider": {"name": "Claude", "model": "claude-opus-5-5"}, "recording": {"live": False},
                "source": {"kind": "file", "ref": "request.txt"}, "dropped_signals": [], "notice": "Notice.",
                "analysis": {"attention": "medium", "looks_normal": [],
                             "signals": [{"type": t, "excerpt": "quoted", "reason": "Why."} for t in types]}}

    def test_signals_that_are_not_pressure_carry_a_short_next_step(self):
        history = "About the request itself: check this person's history before granting it."
        text = render.render_review(self._review("role_escalation_request"))
        self.assertIn(history, text)
        self.assertNotIn("pressure", text.lower())
        both = render.render_review(self._review("role_escalation_request", "fast_access_without_history"))
        self.assertEqual(both.count(history), 2)
        self.assertIn("About the files: ask for a version you can review before merging.",
                      render.render_review(self._review("unreviewable_files")))
        self.assertIn("Ask to keep the discussion in public.",
                      render.render_review(self._review("move_off_public_channel")))
        pressure = {"urgency_or_deadline_pressure", "repeated_insistence", "third_party_pressure_on_maintainer"}
        self.assertEqual(set(render.SIGNAL_NOTES), set(signals.SIGNAL_TYPES) - pressure)
        for kind in pressure:
            out = render.render_review(self._review(kind))
            self.assertFalse(any(note in out for note in render.SIGNAL_NOTES.values()), kind)


OPENAI_FAKE = "sk-proj-FAKEopenaiKEYfortests0123456789abcdef"
OPENROUTER_FAKE = "sk-or-v1-FAKEopenrouterKEY0123456789abcdef0123"


def openai_answer(payload, *, model="gpt-5.6-sol", refusal=None, status="completed", reason=None, usage=(1200, 300, 0)):
    content = [{"type": "refusal", "refusal": refusal}] if refusal else \
        [{"type": "output_text", "text": payload if isinstance(payload, str) else json.dumps(payload)}]
    return {"id": "resp_1", "model": model, "status": status,
            "incomplete_details": {"reason": reason} if reason else None,
            "output": [{"type": "reasoning", "summary": []}, {"type": "message", "content": content}],
            "usage": {"input_tokens": usage[0], "input_tokens_details": {"cached_tokens": usage[2]},
                      "output_tokens": usage[1], "output_tokens_details": {"reasoning_tokens": 100}}}


def openrouter_answer(payload, *, model="google/gemini-4-argon", served="Google AI Studio", finish="stop",
                      native="STOP", refusal=None, cost=0.0123):
    return {"id": "gen-1", "model": model, "provider": served,
            "choices": [{"finish_reason": finish, "native_finish_reason": native,
                         "message": {"role": "assistant", "refusal": refusal,
                                     "content": payload if isinstance(payload, str) else json.dumps(payload)}}],
            "usage": {"prompt_tokens": 1500, "completion_tokens": 400, "prompt_tokens_details": {"cached_tokens": 0},
                      "completion_tokens_details": {"reasoning_tokens": 200}, "cost": cost}}


class FakePost:
    """Stands in for the HTTPS POST: records each call, answers with (status, json) pairs or raises."""

    def __init__(self, *answers):
        self.answers, self.calls = list(answers), []

    def __call__(self, url, *, headers, body, timeout):
        self.calls.append({"url": url, "headers": headers, "body": body})
        answer = self.answers.pop(0)
        if isinstance(answer, Exception):
            raise answer
        return answer[0], answer[1], {"x-request-id": "req_fake"}


class NewProviderTests(unittest.TestCase):
    """GPT (OpenAI) and Gemini (OpenRouter): same task text, pinned model and upstream, fixed errors, no key anywhere."""

    def setUp(self):
        self.ws = Workspace()
        self.addCleanup(self.ws.close)
        with open(self.ws.key_path, "a") as handle:
            handle.write(f"GENHACKS_OPENAI_KEY={OPENAI_FAKE}\nGENHACKS_OPENROUTER_KEY=\"{OPENROUTER_FAKE}\"\n")
        self.task = core.conversation_task(from_text(REQUEST))

    def gpt(self, *answers):
        post = FakePost(*answers)
        return OpenAIProvider(key_path=self.ws.key_path, post=post), post

    def gemini(self, *answers):
        post = FakePost(*answers)
        return OpenRouterGeminiProvider(key_path=self.ws.key_path, post=post), post

    def test_same_text_goes_to_every_provider_only_the_envelope_changes(self):
        gpt, gpt_post = self.gpt((200, openai_answer(GOOD)))
        gem, gem_post = self.gemini((200, openrouter_answer(GOOD)))
        gpt.complete(self.task)
        gem.complete(self.task)
        sent_gpt, sent_gem = gpt_post.calls[0], gem_post.calls[0]
        self.assertEqual(sent_gpt["url"], "https://api.openai.com/v1/responses")
        self.assertEqual(sent_gpt["body"]["instructions"], SYSTEM_PROMPT)
        self.assertEqual(sent_gpt["body"]["input"], [{"role": "user", "content": self.task.user}])
        self.assertEqual(sent_gpt["body"]["text"]["format"]["schema"], signals.ANALYSIS_SCHEMA)
        self.assertEqual(sent_gpt["body"]["model"], "gpt-5.6-sol")
        self.assertEqual(sent_gem["url"], "https://openrouter.ai/api/v1/chat/completions")
        self.assertEqual(sent_gem["body"]["messages"], [{"role": "system", "content": SYSTEM_PROMPT},
                                                        {"role": "user", "content": self.task.user}])
        self.assertEqual(sent_gem["body"]["response_format"]["json_schema"]["schema"], signals.ANALYSIS_SCHEMA)
        self.assertEqual(sent_gem["body"]["model"], "google/gemini-4-argon")
        self.assertNotIn("models", sent_gem["body"])  # no list of alternative models
        routing = sent_gem["body"]["provider"]
        self.assertEqual((routing["only"], routing["allow_fallbacks"]), (["google-ai-studio", "google-vertex"], False))
        self.assertEqual(sent_gpt["headers"]["Authorization"], f"Bearer {OPENAI_FAKE}")
        self.assertEqual(sent_gem["headers"]["Authorization"], f"Bearer {OPENROUTER_FAKE}")

    def test_answers_are_parsed_with_usage_upstream_and_reported_cost(self):
        gem, _ = self.gemini((200, openrouter_answer(GOOD, served="Google")))
        result = core.review_request(from_text(REQUEST), gem, store=self.ws.store, live=True,
                                     ledger=Ledger(self.ws.base / "or.json", 4.0))
        self.assertTrue(result["ok"], result)
        self.assertEqual(result["cost_usd"], 0.0123)  # the cost OpenRouter reported, not our table
        record = json.loads(next((self.ws.base / "recordings" / "gemini").glob("*.json")).read_text())
        self.assertEqual((record["reply"]["served_by"], record["reply"]["model"]), ("Google", "google/gemini-4-argon"))
        gpt, _ = self.gpt((200, openai_answer(GOOD, usage=(1200, 300, 200))))
        reply = gpt.complete(self.task)
        self.assertEqual((reply.ok, reply.usage["input_tokens"], reply.usage["cache_read_input_tokens"]), (True, 1000, 200))
        # standard price since the promotion ended on 2026-11-30: 5 input, 30 output, 0.50 cache read
        self.assertEqual(call_cost("gpt-5.6-sol", reply.usage), round((1000 * 5 + 300 * 30 + 200 * 0.5) / 1e6, 6))

    def test_gemini_price_cap_lets_the_standard_google_endpoints_serve(self):
        # OpenRouter endpoints of google/gemini-4-argon on 2026-12-01: google-ai-studio and google-vertex/global at
        # 4 / 20 per million tokens (Google doubled the price that day), the priority routes at 7.2 / 36. A cap
        # below 4 / 20 leaves no allowed endpoint (OpenRouter answers 404); a cap at 7.2 / 36 lets priority in.
        gem, post = self.gemini((200, openrouter_answer(GOOD)))
        gem.complete(self.task)
        cap = post.calls[0]["body"]["provider"]["max_price"]
        self.assertTrue(cap["prompt"] >= 4.0 and cap["completion"] >= 20.0, cap)
        self.assertTrue(cap["prompt"] < 7.2 and cap["completion"] < 36.0, cap)
        self.assertLessEqual(cap["prompt"], 4.0 * 1.1 + 1e-9)  # small margin over the standard rate
        self.assertLessEqual(cap["completion"], 20.0 * 1.1 + 1e-9)

    def test_another_model_or_upstream_is_not_analyzed(self):
        for provider, _ in (self.gpt((200, openai_answer(GOOD, model="gpt-5.6-mini"))),
                            self.gemini((200, openrouter_answer(GOOD, model="google/gemini-4-argon-lite"))),
                            self.gemini((200, openrouter_answer(GOOD, served="SomeOtherHost")))):
            reply = provider.complete(self.task)
            self.assertEqual((reply.ok, reply.error_kind, reply.billed), (False, "model_mismatch", True))
        ok = self.gpt((200, openai_answer(GOOD, model="gpt-5.6-sol-2026-10-01")))[0].complete(self.task)
        self.assertTrue(ok.ok)

    def test_refusal_and_bad_format_are_results_not_retried(self):
        cases = [(self.gpt((200, openai_answer(None, refusal="I can't help with that."))), "refusal"),
                 (self.gemini((200, openrouter_answer("", finish="content_filter", native="SAFETY"))), "refusal"),
                 (self.gpt((200, openai_answer("not json"))), "bad_answer"),
                 (self.gemini((200, openrouter_answer("{}", finish="length", native="MAX_TOKENS"))), "truncated")]
        for n, ((provider, post), kind) in enumerate(cases):
            result = core.review_request(from_text(f"{REQUEST} ({n})"), provider, store=self.ws.store, live=True,
                                         ledger=Ledger(self.ws.base / f"{provider.name}.json", 4.0))
            self.assertEqual(result["error"]["kind"], kind)
            self.assertEqual(len(post.calls), 1)

    def test_one_retry_only_on_network_or_server_error(self):
        provider, post = self.gpt((503, None), (200, openai_answer(GOOD)))
        reply = provider.complete(self.task)
        self.assertEqual((reply.ok, reply.attempts, len(post.calls)), (True, 2, 2))
        provider, post = self.gemini(providers_mod.HttpFailure("timeout"), providers_mod.HttpFailure("network"),
                                     (200, openrouter_answer(GOOD)))
        reply = provider.complete(self.task)
        self.assertEqual((reply.ok, reply.error_kind, len(post.calls)), (False, "network", 2))
        provider, post = self.gpt((429, {"error": {"message": f"bad key {OPENAI_FAKE}"}}))
        reply = provider.complete(self.task)
        self.assertEqual((reply.error_kind, reply.billed, len(post.calls)), ("rate_limited", False, 1))
        self.assertNotIn(OPENAI_FAKE, reply.error_message)

    def test_keys_never_reach_recordings_ledger_or_results(self):
        echo = {**GOOD, "looks_normal": [f"keys {OPENAI_FAKE} {OPENROUTER_FAKE}"]}
        for provider, _ in (self.gpt((200, openai_answer(echo))), self.gemini((200, openrouter_answer(echo)))):
            result = core.review_request(from_text(REQUEST), provider, store=self.ws.store, live=True,
                                         ledger=Ledger(self.ws.base / f"{provider.name}.json", 4.0))
            text = json.dumps(result)
            for key in (OPENAI_FAKE, OPENROUTER_FAKE):
                self.assertNotIn(key, text)
                self.assertNotIn(key, self.ws.all_written_text())
                self.assertNotIn(key[10:30], self.ws.all_written_text())

    def test_missing_key_stops_before_any_call(self):
        self.ws.key_path.write_text("GENHACKS_ANTHROPIC_KEY=x\n")
        provider, post = self.gpt()
        reply = provider.complete(self.task)
        self.assertEqual((reply.error_kind, post.calls), ("no_key", []))

    def test_each_account_has_its_own_ledger_and_limit(self):
        with mock.patch("ajar.review.spend.LEDGER_DIR", self.ws.base):
            gpt_ledger, gem_ledger = ledger_for("gpt"), ledger_for("gemini")
        self.assertEqual((gpt_ledger.path.name, gpt_ledger.limit_usd), ("gastos-openai.json", 4.0))
        self.assertEqual((gem_ledger.path.name, gem_ledger.limit_usd), ("gastos-openrouter.json", 4.0))
        gpt_ledger.add(provider="gpt", model="gpt-5.6-sol", purpose="t", request_hash="h", usage={}, cost=3.9)
        provider, post = self.gpt((200, openai_answer(GOOD)))
        result = core.review_request(from_text(REQUEST), provider, store=self.ws.store, live=True, ledger=gpt_ledger)
        self.assertEqual((result["error"]["kind"], post.calls), ("budget", []))
        self.assertEqual(gem_ledger.total(), 0.0)



class PanelResultTests(unittest.TestCase):
    """data/precomputed/panel matches what the recordings give, with no network."""
    DIR = PRECOMPUTED_DIR / "panel"
    ORDER = ("claude", "gpt", "gemini")

    def test_every_case_panel_matches_the_recordings(self):
        all_cases = load_cases() + load_cases(cases_mod.HARD_CASES_DIR) + cases_mod.load_text_cases()
        self.assertEqual(len(all_cases), 33)
        built = {name: providers_mod.PROVIDERS[name]() for name in self.ORDER}
        for case in all_cases:
            saved = json.loads((self.DIR / f"{case.id}.json").read_text())
            results = [core.review_request(case.request(), built[n], live=False) for n in self.ORDER]
            for name, result in zip(self.ORDER, results):
                entry = saved["providers"][name]
                self.assertNotEqual(result.get("error", {}).get("kind"), "no_recording", (case.id, name))
                self.assertEqual(entry["status"] == "analyzed", result["ok"], (case.id, name))
                if result["ok"]:
                    self.assertEqual(entry["attention"], result["analysis"]["attention"])
                    self.assertEqual(entry["answered_by"], result["provider"]["answered_by"])
            combined = panel.combine(results, request_text=case.request().text)
            self.assertEqual(saved["panel"], combined, case.id)
            self.assertEqual(saved["verdict"], combined["attention"] if combined["status"] == "combined"
                             else "not_enough_answers")

    def test_new_provider_recordings_name_model_upstream_and_cost(self):
        for name, served in (("gpt", {"openai"}), ("gemini", set(providers_mod.GEMINI_SERVED_BY))):
            records = [json.loads(p.read_text()) for p in (ROOT / "data" / "recordings" / name).glob("*.json")]
            self.assertGreaterEqual(len(records), 33)
            for record in records:
                self.assertIsInstance(record["cost_usd"], float)
                if record["reply"]["error_kind"] != "model_mismatch":
                    self.assertIn(record["reply"]["served_by"], served)
                    self.assertTrue(record["reply"]["model"].startswith(built_model(name)))

    def test_mode2_panel_has_labels_and_votes_only(self):
        saved = json.loads((self.DIR / "mode2-blind.json").read_text())
        self.assertEqual([i["label"] for i in saved["items"]], [f"Item {n}" for n in range(1, 9)])
        allowed = {"flagged", "not_flagged", "declined", "model_mismatch", "invalid_format", "truncated", "error"}
        for item in saved["items"]:
            self.assertEqual(set(item), {"label", "votes", "verdict", "analyzed_by", "needs_review"})
            self.assertEqual(set(item["votes"]), set(self.ORDER))
            self.assertTrue(set(item["votes"].values()) <= allowed)
            self.assertEqual({k: item[k] for k in ("verdict", "analyzed_by", "needs_review")},
                             panel.files_verdict(item["votes"]))
        text = (self.DIR / "mode2-blind.json").read_text()
        for leak in ('"reason"', '"s1"', '"n1"', "suspicious", "gabarito"):
            self.assertNotIn(leak, text)


def built_model(name):
    return providers_mod.PROVIDERS[name]().model


if __name__ == "__main__":
    unittest.main()
