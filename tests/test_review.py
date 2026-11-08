"""The request review: fixed vocabulary, providers, recordings, spending control, key safety, inputs, cases.

No network and no API calls: the Claude client is a fake, and the cases use recorded answers.
"""
import ast
import contextlib
import io
import json
import os
import stat
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

from effperm import cli
from effperm.review import core, panel, signals
from effperm.review.cases import PRECOMPUTED_DIR, check_expectations, load_cases
from effperm.review.inputs import InputError, from_github, from_text, load_input
from effperm.review.keyfile import KeyFileError, Secret, load_key, scrub
from effperm.review.prompts import SYSTEM_PROMPT
from effperm.review.providers import ClaudeProvider, PlaceholderProvider, ProviderReply, Task, gemini_provider, gpt_provider
from effperm.review.recordings import RecordStore
from effperm.review.spend import Ledger, call_cost, worst_case_cost
from tests.test_core import TERMINAL_CALLS, TERMINAL_MODULES
from tests.test_effperm import FakeApi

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
        for path in (ROOT / "effperm").rglob("*.py"):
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
        with mock.patch("effperm.review.providers.PROVIDERS", {"claude": lambda: provider}), \
                mock.patch("effperm.review.spend.DEFAULT_LEDGER", self.ws.ledger.path), \
                mock.patch("effperm.review.recordings.DEFAULT_DIR", self.ws.store.directory), \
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
        with mock.patch("effperm.review.core.SYSTEM_PROMPT", SYSTEM_PROMPT + " "):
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
        for provider in (gpt_provider(), gemini_provider()):
            reply = provider.complete(Task("conversation", "s", "u", {}))
            self.assertEqual((reply.ok, reply.error_kind, reply.billed), (False, "not_configured", False))
            result = core.review_request(from_text(REQUEST), provider, store=self.ws.store, live=True,
                                         ledger=self.ws.ledger)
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
        self.assertEqual(combined["attention"], "medium")

    def test_one_provider_is_not_a_panel(self):
        combined = panel.combine([self._result("claude", "high", "repeated_insistence"), {"ok": False}])
        self.assertEqual((combined["status"], combined["signals"], combined["attention"]), ("not_enough_answers", [], None))


class CoreShapeTests(unittest.TestCase):
    def test_review_core_has_no_terminal_code(self):
        for name in REVIEW_CORE:
            tree = ast.parse((ROOT / "effperm" / "review" / f"{name}.py").read_text(encoding="utf-8"))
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


if __name__ == "__main__":
    unittest.main()
