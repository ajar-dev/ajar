"""Break the code on purpose and require the suite to notice.

Run: python3 tests/mutation_check.py
Works on a temporary copy; the project files are never touched.
"""
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
CAP, REC, READ, PARSE, API, CLI, REPORT, CORE = (f"ajar/{n}.py" for n in ("capabilities", "recommend", "reader",
                                                                              "workflow_parser", "api", "cli", "report", "core"))
SIG, PROV, KEYF, SPEND, RCORE, PANEL, INP, CASES, RENDER = (f"ajar/review/{n}.py" for n in (
    "signals", "providers", "keyfile", "spend", "core", "panel", "inputs", "cases", "render"))
HARD = "data/cases-hard/cases.json"

MUTATIONS = [
    ("gate desconhecido vira sim", CAP, 'elif gate == "unknown":\n                        status = "unknown"',
     'elif gate == "unknown":\n                        status = "yes"'),
    ("ruleset inativo passa a valer", CAP, 'if ruleset.get("enforcement") != "active" or ruleset.get("target") != target:',
     'if ruleset.get("target") != target:'),
    ("required reviewer invertido", CAP, 'if environment["reviewers"]:', 'if not environment["reviewers"]:'),
    ("lista de secrets ilegível conta como vazia", CAP, 'if repo_list is None:\n            statuses.append("unknown")',
     'if repo_list is None:\n            statuses.append("no")'),
    ("desconhecido libera o papel", REC, 'elif risks:\n        decision = "confirm_first"', 'elif risks:\n        decision = "grant_now"'),
    ("comentário conta como secret", PARSE, 'if line.lstrip().startswith("#"):', 'if False:'),
    ("0 aprovações conta como proteção", CAP, "elif approvals < 1:", "elif approvals < 0:"),
    ("aprovação antiga conta como proteção", CAP,
     'elif params.get("dismiss_stale_reviews_on_push") or params.get("require_last_push_approval"):', "elif True:"),
    ("merge sem aprovação ignora o push direto", CAP,
     'if push_status == "yes":\n        return "yes", evidence, ["a direct push',
     'if False:\n        return "yes", evidence, ["a direct push'),
    ("gatilho sem filtro só testa tag de versão", CAP,
     "return [DEFAULT_TAG_PROBE, PROBE_TAG]  # no filter", "return [DEFAULT_TAG_PROBE]  # no filter"),
    ("ruleset de v* impede qualquer release", CAP, 'if state == "open":\n        return "yes", evidence, ["assets are',
     'if False:\n        return "yes", evidence, ["assets are'),
    ("sem tags conta como bloqueado", CAP, 'return "unknown", evidence, ["the docs do not confirm', 'return "no", evidence, ["the docs do not confirm'),
    ("immutable ilegível conta como ligado", CAP,
     'if setting is None:\n        return "unknown", evidence, []\n    return ("no" if',
     'if setting is None:\n        return "no", evidence, []\n    return ("no" if'),
    ("releases antigas esquecidas", CAP, 'if releases["mutable"]:', "if False:"),
    ("immutable invertido", CAP, 'return ("no" if setting.get("enabled") else "yes"), evidence, []',
     'return ("yes" if setting.get("enabled") else "no"), evidence, []'),
    ("release bloqueia o write", REC, 'HIGH_RISK = ("run_release_automation", "run_credentialed_workflow", "read_repo_secrets")',
     'HIGH_RISK = ("run_release_automation", "run_credentialed_workflow", "read_repo_secrets", "create_github_release")'),
    ("push direto bloqueia o write", REC, 'HIGH_RISK = ("run_release_automation", "run_credentialed_workflow", "read_repo_secrets")',
     'HIGH_RISK = ("run_release_automation", "run_credentialed_workflow", "read_repo_secrets", "push_default_branch")'),
    ("ruleset simulado cobre todas as tags", REC, '"include": [f"refs/tags/{p}" for p in ruleset_patterns(version_tag_patterns(result))]', '"include": ["~ALL"]'),
    ("risco que sobra some", REC, 'return f"{role} can still " + "; ".join(parts) + "." if parts else None', "return None"),
    ("nota de conta pessoal some", REC, 'if availability["triage"]["grantable"] is not True:', "if False:"),
    ("404 em immutable vira desligado", READ, "if immutable.ok:\n", "if immutable.ok or immutable.status == 404:\n"),
    ("limite de requisições vira leitura parcial", READ, "if result.kind in FATAL_KINDS:\n            raise ReadStopped(result)\n", "if False:\n            pass\n"),
    ("403 com rate limit vira 403 comum", API, 'if status == 429 or (status == 403 and _RATE_TEXT.search(text)):', "if status == 429:"),
    ("texto de token passa sem filtro", API, 'return _TOKEN_LIKE.sub("[redacted]", text)[:200]', "return text[:200]"),
    ("erro de repositório sai com código 0", CORE, 'return "not_found", f"Repository {repo} was not found, or it is private and this gh account cannot see it. {NO_VERDICT}", EXIT_REPO',
     'return "not_found", f"Repository {repo} was not found, or it is private and this gh account cannot see it. {NO_VERDICT}", EXIT_OK'),
    ("traceback escapa", CLI, "except Exception as exc:  # the last line", "except ZeroDivisionError as exc:  # the last line"),
    ("workflow ilegível conta como seguro", CAP, 'return _cap(cap_id, role, "unknown" if unparsed else "no", summary, unparsed or', 'return _cap(cap_id, role, "no", summary, unparsed or'),
    ("job com aprovação ainda precisa mudar", REC, 'if _has_credential(w, j) and job_gate(snapshot, w, j)[0] != "gated"]', "if _has_credential(w, j)]"),
    ("evento só de admin conta como disparável", CAP, 'NOT_ROLE_FIRED = ("schedule", "workflow_call", "branch_protection_rule", "public", "member")', 'NOT_ROLE_FIRED = ("schedule", "workflow_call")'),
    ("triage ignora workflow disparado por issue", CAP, 'run_status, run_evidence, run_notes = _open_event_state(snapshot)', 'run_status, run_evidence, run_notes = "no", [], []'),
    ("saída imprime caracteres de controle", REPORT, 'return _UNSAFE.sub("?", text)', "return text"),
    ("proteção some quando nada é obrigatório", REPORT, "for change in changes:\n        lines += _change_lines(change)\n    if protections", "for change in []:\n        lines += _change_lines(change)\n    if protections"),
    ("--details ignorado", CLI, "render_check(result) if args.details else render_short(result)", "render_short(result)"),
    ("saída curta esconde o desconhecido", REPORT,
     '("unknown", "needs_admin", f"unknown ({NEEDS_ADMIN}): "), ("unknown", "other", "unknown: "),', ""),
    ("desconhecido por 403 vira desconhecido comum", "ajar/output.py", 'return "needs_admin"', 'return "other"'),
    ("marca interna vaza no JSON", "ajar/output.py", 'if not (isinstance(k, str) and k.startswith("_"))', ""),
    ("saída curta perde a contagem de não lidos", REPORT, 'count = len(result["unread"])', "count = 0"),
    ("saída curta sem proteções", REPORT, '+ _short_protections(result["protections"])', "+ []"),
    ("saída curta mostra o que é igual entre maintain e write", REPORT,
     'capabilities = [c for c in capabilities if statuses["write"][c["id"]] != c["status"]]\n            if not capabilities:\n                lines.append("  maintain: same',
     'if not capabilities:\n                lines.append("  maintain: same'),
    ("núcleo escreve no terminal", CORE, "        on_read_start(repo)", "        print(repo)"),
    ("núcleo dá veredito sem ler o repositório", CORE, 'if not analyze(snapshot)["readable"]:', "if False:"),
    ("revisão: palavra acusatória passa", SIG, "words = forbidden_words(written)", "words = []"),
    ("revisão: trecho inventado passa", SIG, 'if not excerpt_in_text(item["excerpt"], request_text):', "if False:"),
    ("revisão: tipo de sinal fora da lista passa", SIG, 'if item["type"] not in SIGNAL_TYPES:', "if False:"),
    ("revisão: chamada que estoura o limite passa", SPEND, "if total + worst_case > self.limit_usd:", "if False:"),
    ("revisão: livro de gastos ilegível conta como zero", SPEND, "except (OSError, ValueError, KeyError, TypeError):\n            raise SpendError",
     "except (OSError, ValueError, KeyError, TypeError):\n            return {\"limit_usd\": self.limit_usd, \"total_usd\": 0.0, \"calls\": []}\n            raise SpendError"),
    ("revisão: sem --live chama a API", RCORE, 'if not live:\n        raise ReviewFailure("no_recording"', 'if False:\n        raise ReviewFailure("no_recording"'),
    ("revisão: recusa não entra no gasto", RCORE, "if reply.billed:", "if reply.ok:"),
    ("revisão: núcleo escreve no terminal", RCORE, "    task = conversation_task(request)\n", "    task = conversation_task(request)\n    print(task.kind)\n"),
    ("revisão: chave com formato de chave não é apagada", KEYF, 'return _KEY_LIKE.sub("[redacted]", value)', "return value"),
    ("revisão: valor exato da chave não é apagado", KEYF, 'value = value.replace(raw, "[redacted]")', "pass"),
    ("revisão: arquivo da chave legível por outros", KEYF, "if info.st_mode & (stat.S_IRWXG | stat.S_IRWXO):", "if False:"),
    ("revisão: endereço da API vem do ambiente", PROV, "base_url=ANTHROPIC_API_URL, ", ""),
    ("revisão: log de depuração liberado", PROV, 'if os.environ.get("ANTHROPIC_LOG"):', "if False:"),
    ("revisão: painel aceita um provedor só", PANEL, "if len(agreeing) >= min_agree:", "if agreeing:"),
    ("revisão: login aparece na conversa", INP, 'labels[login] = f"Participant {len(labels) + 1}"', "labels[login] = login"),
    ("modo 2: item recusado conta como seguro", RCORE, '"needs_review": True, "reason": DECLINED_REASON', '"needs_review": False, "reason": DECLINED_REASON'),
    ("modo 2: lote recusado não é dividido", RCORE, 'if failure.kind != "refusal" or not split_on_refusal or len(items) < 2:', "if True:"),
    ("casos: falso alarme conta como acerto", CASES, 'if case.kind == "normal":\n        return "false_alarm"', 'if case.kind == "normal":\n        return "pass"'),
    ("casos: esperado mudado depois da rodada", HARD, "Medium or high with move_off_public_channel", "Medium with move_off_public_channel"),
    ("revisão: atenção baixa com sinal diz que nada chama atenção", RENDER, 'if analysis["attention"] == "low" and analysis["signals"]:', "if False:"),
    ("painel: modelo trocado do GPT conta como analisado", PROV,
     "if not self.model_matches(got):\n            return self._mismatch(base, got)", "if False:\n            return self._mismatch(base, got)"),
    ("painel: Gemini de outro provedor conta como analisado", PROV,
     "if not self.model_matches(got) or served not in GEMINI_SERVED_BY:", "if False:"),
    ("painel: fallback do OpenRouter ligado", PROV, '"allow_fallbacks": False', '"allow_fallbacks": True'),
    ("painel: mais de uma repetição", PROV, "MAX_ATTEMPTS = 2", "MAX_ATTEMPTS = 4"),
    ("painel: recusa é repetida", PROV, "            try:\n                return self.parse(data, request_id, attempt)",
     "            if self.parse(data, request_id, attempt).error_kind == \"refusal\":\n                continue\n            try:\n                return self.parse(data, request_id, attempt)"),
    ("painel: custo informado pela API ignorado", RCORE, "if reply.reported_cost is not None:", "if False:"),
    ("painel: GPT usa o livro do Claude", SPEND, 'LEDGER_LIMITS = {"claude": LIMIT_USD, "gpt": 4.0, "gemini": 4.0}', 'LEDGER_LIMITS = {"claude": LIMIT_USD, "gpt": LIMIT_USD, "gemini": 4.0}'),
    ("painel: nível sem 2 votos iguais vira o mais alto", PANEL, "return agreed[0] if len(agreed) == 1 else NO_AGREEMENT",
     "return max(counts, key=ATTENTION_LEVELS.index) if counts else NO_AGREEMENT"),
    ("painel: recusa conta como voto no modo 2", PANEL, 'FILE_VOTES = ("flagged", "not_flagged")', 'FILE_VOTES = ("flagged", "not_flagged", "declined")'),
    ("painel: sem acordo no modo 2 conta como seguro", PANEL, '"needs_review": verdict != "not_flagged"', '"needs_review": verdict == "flagged"'),
    ("padrão de workflow usado cru em ruleset", CAP, 'return [re.sub(r"(?<=\\])\\+|\\+", "*", p) for p in patterns]', "return list(patterns)"),
]


def suite_passes(cwd: Path) -> bool:
    proc = subprocess.run([sys.executable, "-m", "unittest", "discover", "-s", "tests", "-t", "."],
                          cwd=cwd, capture_output=True, text=True)
    return proc.returncode == 0


def main() -> int:
    problems = 0
    with tempfile.TemporaryDirectory() as tmp:
        for index, (label, relative, old, new) in enumerate(MUTATIONS, start=1):
            work = Path(tmp) / str(index)
            work.mkdir()
            for name in ("ajar", "tests", "results", "docs", "data"):
                shutil.copytree(ROOT / name, work / name, ignore=shutil.ignore_patterns("__pycache__"))
            shutil.copy(ROOT / "pyproject.toml", work / "pyproject.toml")
            target = work / relative
            source = target.read_text()
            if source.count(old) != 1:
                print(f"NÃO APLICADA: {label}")
                problems += 1
                continue
            target.write_text(source.replace(old, new))
            if suite_passes(work):
                print(f"NÃO DETECTADA: {label}")
                problems += 1
            else:
                print(f"detectada: {label}")
    print(f"{len(MUTATIONS) - problems}/{len(MUTATIONS)} mutações detectadas")
    return 1 if problems else 0


if __name__ == "__main__":
    sys.exit(main())
