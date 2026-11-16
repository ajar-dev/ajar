"""Break the code on purpose and require the suite to notice.

Run: .venv/bin/python tests/mutation_check.py (with the .venv: without FastAPI tests/test_server.py is skipped)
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
APPLY, WRITE = "ajar/apply.py", "ajar/write_api.py"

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
    ("risco que sobra some", REC, 'return f"{role} can still " + "; ".join(confirmed) + "." if confirmed else None',
     "return None"),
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
     '("unknown", "needs_admin", "unknown ({admin}): "),\n', ""),
    ("desconhecido por 403 vira desconhecido comum", "ajar/output.py", 'return "needs_admin"', 'return "other"'),
    ("marca interna vaza no JSON", "ajar/output.py", 'if not (isinstance(k, str) and k.startswith("_"))', ""),
    ("saída curta perde a contagem de não lidos", REPORT, 'count = len(result["unread"])', "count = 0"),
    ("saída curta sem proteções", REPORT, '+ _short_protections(result["protections"])', "+ []"),
    ("saída curta mostra o que é igual entre maintain e write", REPORT,
     'capabilities = [c for c in capabilities if statuses["write"][c["id"]] != c["status"]]\n            if not capabilities:\n                lines.append("  maintain: same',
     'if not capabilities:\n                lines.append("  maintain: same'),
    ("núcleo escreve no terminal", CORE, "        on_read_start(repo)", "        print(repo)"),
    ("núcleo dá veredito sem ler o repositório", CORE, 'if not analyze(snapshot)["readable"]:', "if False:"),
    # Two reasons apart (required change x failed reads), the token permission of each read, the plan warning.
    ("check: topo volta a culpar a leitura", "ajar/output.py", 'if waiting and changes and rec["decision"] == "confirm_first":', "if False:"),
    ("check: leitura que segura o papel some", REC, 'reads = [u["what"] for u in analysis["unread"] if _endpoint_key(u.get("endpoint")) in behind]',
     "reads = []"),
    ("check: o que fica aberto por outro motivo some", REC, 'unresolved = [c["id"] for c in still if c["status"] == "yes"', 'unresolved = [c["id"] for c in [] if c["status"] == "yes"'),
    ("check: condição antiga em confirm_first", REC, 'elif waiting and (waiting["reads"] or waiting["unresolved"] or decision == "confirm_first"):',
     'elif waiting and (waiting["reads"] or waiting["unresolved"]):'),
    ("check: impacto afirmado sem recalcular", REC, "        changed_rec = recommend(safest, intent)\n", "        changed_rec = rec\n"),
    ("check: leituras conjuntas ignoradas", REC, "    if len(together) > 1:", "    if False:"),
    ("check: forma mais segura de Actions vira ligado", REC, '{"enabled": False, "endpoint": "simulated"}, "Actions is disabled here"',
     '{"enabled": True, "endpoint": "simulated"}, "Actions is disabled here"'),
    ("relatório: permissão errada no mapa", "ajar/output.py", '(re.compile(r"/immutable-releases"), "Administration: read"),',
     '(re.compile(r"/immutable-releases"), "Contents: read"),'),
    ("relatório: conta sem admin vira falta de permissão do token", "ajar/output.py", 'elif admin is True and _FINE_GRAINED_403.search(reason):',
     "elif _FINE_GRAINED_403.search(reason):"),
    ("relatório: conselho de token com causa mista", "ajar/output.py", 'if not blocked or any(u.get("cause") != "token" for u in blocked):',
     "if not blocked:"),
    ("relatório: 403 clássico de admin vira do token", "ajar/output.py", 'if _ROLE_403.search(reason) or (admin is False', "if (admin is False"),
    ("relatório: lista de não lidos sem como ler", REPORT, 'lines += _wrap(item["how_to_read"], "    to read it: ", "      ")', "pass"),
    ("relatório: rótulo diz admin quando é o token", REPORT, 'return TOKEN_LACKS if result.get("token_advice") else NEEDS_ADMIN', "return NEEDS_ADMIN"),
    ("check: viewer_admin gravado sem 403", READ, 'if isinstance(viewer_admin, bool) and any(u.get("status") == 403 and not u.get("plan") for u in reader.unread):',
     "if isinstance(viewer_admin, bool):"),
    ("plano: grant_now sem aviso de write sem proteção", REC, 'elif decision == "grant_now" and simulation:', "elif False:"),
    ("plano: aviso no grant_now some da saída curta", REPORT, '"RECOMMENDED NOW: ", "  ")\n    if rec.get("plan_warning"):',
     '"RECOMMENDED NOW: ", "  ")\n    if False:'),
    # Environment that only limits branches, reached by write's own push to the default branch.
    ("deploy: regra de branch vale para qualquer gatilho", CAP, '*((role, trigger) if kind == "branch" else ())',
     "*(role, trigger)"),
    ("deploy: gatilho que não roda na branch padrão conta", CAP,
     'if role not in PUSH_ROLES or not fires_on_default_push(trigger, branch):', "if role not in PUSH_ROLES:"),
    ("deploy: protected branches only conta como regra lida", CAP,
     'if not policy.get("custom_branch_policies"):\n        return "unknown"', 'if False:\n        return "unknown"'),
    ("deploy: regras de branch não lidas viram vagas", CAP,
     'if environment.get("branch_patterns") is None:\n        return "unknown", [gap(',
     'if False:\n        return "unknown", [gap('),
    ("deploy: padrão não modelado conta como permitido", CAP, "return None if unmodeled else False",
     "return True if unmodeled else False"),
    ("deploy: regra de tag conta como branch", CAP, 'if rule.get("type") == "tag":\n            continue', "if False:\n            continue"),
    ("deploy: * do environment passa da barra", CAP, 'regex = _plain_glob(rule.get("name"), "[^/]*")',
     'regex = re.compile(fnmatch.translate(rule.get("name") or ""))'),
    ("deploy: regras custom não lidas contam como nenhuma", CAP, "if custom is None:\n        return", "if False:\n        return"),
    ("deploy: regra custom ignorada", CAP, "if custom:\n        return", "if False:\n        return"),
    ("deploy: rulesets ilegíveis ignorados", CAP,
     'if snapshot.get("rulesets") is None:\n        return "unknown", [gap(api_ev(f"GET /repos/{repo[\'full_name\']}/rulesets"',
     'if False:\n        return "unknown", [gap(api_ev(f"GET /repos/{repo[\'full_name\']}/rulesets"'),
    ("deploy: push bloqueado ignorado", CAP, 'if push != "yes":\n        return "unknown", [vague(',
     'if False:\n        return "unknown", [vague('),
    ("deploy: filtro só de tag dispara na branch", CAP,
     'return "tags" not in trigger and "tags_ignore" not in trigger', "return True"),
    ("deploy: filtro negado ignorado", CAP, 'if any(p.startswith("!") for p in patterns):\n        return False',
     "if False:\n        return False"),
    ("deploy: leitor não lê regras custom", READ, 'if policy and policy.get("custom_branch_policies") and not reviewers:',
     "if False:"),
    ("deploy: regras custom ilegíveis viram vazias", READ, "custom_rules = None\n            if policy",
     "custom_rules = []\n            if policy"),
    ("deploy: motivo do desconhecido some do topo", CAP,
     '        failed = [e for e in push_evidence if e.get("_unread") or e.get("_vague")]\n',
     '        failed = []\n'),
    ("deploy: ? no padrão do environment vira literal", CAP, r'if re.search(r"[?\[\]{}\\!+]", pattern',
     r'if re.search(r"[\[\]{}\\!+]", pattern'),
    ("deploy: [ ] no padrão do environment vira literal", CAP, r'if re.search(r"[?\[\]{}\\!+]", pattern',
     r'if re.search(r"[?{}\\!+]", pattern'),
    ("deploy: { } no padrão do environment vira literal", CAP, r'if re.search(r"[?\[\]{}\\!+]", pattern',
     r'if re.search(r"[?\[\]\\!+]", pattern'),
    ("deploy: suposição de Actions ligado some do YES", CAP,
     'return [ACTIONS_UNREAD_NOTE] if snapshot.get("actions") is None else []', "return []"),
    ("deploy: chave assumptions some com Actions não lido", CAP,
     'return [ACTIONS_ASSUMPTION] if snapshot.get("actions") is None else []', "return []"),
    ("deploy: assumptions aparece com Actions lido", CAP,
     'return [ACTIONS_ASSUMPTION] if snapshot.get("actions") is None else []', "return [ACTIONS_ASSUMPTION]"),
    ("deploy: suposição de Actions volta no NO com caminhos lidos", CAP,
     'assumptions=assumed if status != "no" else None)', "assumptions=assumed)"),
    ("deploy: UNKNOWN perde a suposição de Actions", CAP,
     'assumptions=assumed if status != "no" else None)', 'assumptions=assumed if status == "yes" else None)'),
    ("deploy: NEEDS APPROVAL perde a suposição de Actions", CAP,
     'assumptions=assumed if status != "no" else None)', 'assumptions=assumed if status not in ("no", "gated") else None)'),
    ("propriedade: maintain perde a suposição de Actions", CAP,
     'assumptions=assumed if status != "no" else None)',
     'assumptions=assumed if status != "no" and role != "maintain" else None)'),
    ("propriedade: read_repo_secrets perde a suposição de Actions", CAP,
     'assumptions=None if status == "no" else assumed))', "assumptions=None))"),
    ("deploy: JSON perde a chave assumptions", "ajar/output.py",
     'if cap.get("assumptions"):\n        out["assumptions"]', 'if False:\n        out["assumptions"]'),
    ("deploy: --details não diz a suposição ao lado do YES", REPORT,
     'assumed = "".join(f", {ASSUMPTION_TEXT[a]}" for a in cap.get("assumptions", []))', 'assumed = ""'),
    ("deploy: suposição vaza na saída curta", REPORT,
     '    return SHORT_ROLE.get(cap["id"], cap["summary"])\n',
     '    return SHORT_ROLE.get(cap["id"], cap["summary"]) + "".join(f", {ASSUMPTION_TEXT[a]}" for a in cap.get("assumptions", []))\n'),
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
    ("apply: confirmação errada aplica", CLI, 'if plan["steps"] and _ask(confirm_prompt(plan)) != ap.confirm_text(args.repo):',
     'if plan["steps"] and _ask(confirm_prompt(plan)) is None:'),
    ("apply: --plan pede confirmação ou escreve", CLI, 'if args.plan:\n        print', 'if False:\n        print'),
    ("apply: immutable sem confirmação própria", CLI, "if _ask(immutable_prompt()) == ap.IMMUTABLE_CONFIRM:",
     "if _ask(immutable_prompt()) is not None:"),
    ("apply: immutable entra na confirmação geral", APPLY, '"steps": [s for s in steps if s["id"] != "immutable_releases"],',
     '"steps": steps,'),
    ("apply: não-admin passa", APPLY, 'if (data.get("permissions") or {}).get("admin") is not True:', "if False:"),
    ("apply: trava do sandbox desligada", WRITE, "if only is not None and repo != only:", "if False:"),
    ("apply: escreve fora do repositório", WRITE, 'if not path.startswith(prefix) or ".." in path:', "if False:"),
    # The write guard is an exact allow-list (tests/test_write_guard.py). Widening WRITABLE or dropping the
    # WRITE_METHODS check alone changes nothing now: the list refuses the same paths and methods (equivalent).
    ("trava: lista exata removida (só o primeiro trecho)", WRITE,
     "    if not any(method in methods and form.fullmatch(rest) for methods, form in ALLOWED_WRITES):",
     "    if False:"),
    ("trava: %2e deixa de ser recusado", WRITE, 'if "%2e" in path.lower():', "if False:"),
    ("trava: %2e só em minúscula", WRITE, 'if "%2e" in path.lower():', 'if "%2e" in path:'),
    ("trava: barra, contrabarra e % codificados passam", WRITE,
     'if re.search(r"%(?:2f|5c|25)", path, re.IGNORECASE):', "if False:"),
    ("trava: segmentos secrets, variables e actions passam", WRITE,
     "    if any(segment.lower() in NEVER_SEGMENTS for segment in rest.split(\"/\")):", "    if False:"),
    ("trava: nome de environment aceita barra", WRITE, r"(?:[A-Za-z0-9_.~-]|%[0-9A-Fa-f]{2})+",
     r"(?:[A-Za-z0-9_.~/-]|%[0-9A-Fa-f]{2})+"),
    ("trava: nome de environment só de pontos passa", WRITE, r'_ENV = r"(?!\.+\Z)', '_ENV = r"'),
    ("trava: id de ruleset aceita qualquer coisa", WRITE, 're.compile(r"rulesets/[0-9]+")', 're.compile(r"rulesets/[^?]+")'),
    ("trava: PUT em deployment-branch-policies", WRITE,
     '(("POST",), re.compile(_ENV_FORM + r"/deployment-branch-policies")),',
     '(("POST", "PUT"), re.compile(_ENV_FORM + r"/deployment-branch-policies")),'),
    ("apply: falha no meio não para", APPLY, '            persist(record)\n            return record\n        record["actions"].append',
     '            persist(record)\n            continue\n        record["actions"].append'),
    ("apply: desfazer só gravado no fim", APPLY, 'record["actions"].append(_action_for(step, result))\n        persist(record)',
     'record["actions"].append(_action_for(step, result))'),
    ("apply: ruleset igual não é pulado", APPLY, "if same_ruleset_settings(detail.data, body):", "if False:"),
    ("apply: ruleset do Ajar existente é duplicado", APPLY,
     'if existing is None:\n        return {"id": change_id, "action": "create"', 'if True:\n        return {"id": change_id, "action": "create"'),
    ("apply: ruleset com bypass para write", APPLY, "ADMIN_ROLE_ID = 5", "ADMIN_ROLE_ID = 4"),
    ("apply: ambiente existente perde as regras", APPLY, "body = copy.deepcopy(previous)\n    body.update(reviewers=reviewers +",
     "body = environment_body(None)\n    body.update(reviewers=reviewers +"),
    ("apply: ruleset ilegível é escrito mesmo assim", APPLY, 'if snapshot.get("rulesets") is None:\n        return None, "rulesets could not',
     'if False:\n        return None, "rulesets could not'),
    ("undo: apaga ambiente com secrets", APPLY, "if count is None or count > 0:", "if False:"),
    ("undo: apaga ruleset renomeado", APPLY, 'if detail.get("name") != action["name"]:', "if False:"),
    ("undo: aceita ruleset que o Ajar não criaria", APPLY,
     'if action["type"] == "ruleset" and not str(action.get("name", "")).startswith(PREFIX):', "if False:"),
    ("undo: confirmação errada desfaz", CLI, 'if _ask(undo_prompt(plan)) != ap.undo_confirm_text(record["repo"]):',
     'if _ask(undo_prompt(plan)) is None:'),
    ("undo: immutable não é desligado", APPLY,
     'if current.ok and isinstance(current.data, dict) and current.data.get("enabled") is False:', "if True:"),
    ("apply: ambiente novo sem restrição de branch", APPLY,
     "prevent_self_review=True,\n                    deployment_branch_policy=dict(CUSTOM_POLICY))", "prevent_self_review=True)"),
    ("apply: regras de branch e tag não enviadas", APPLY, 'for policy in step.get("policies") or []:', "for policy in []:"),
    ("apply: tags de versão fora das regras do ambiente", APPLY,
     'return [{"name": branch, "type": "branch"}] + [{"name": t, "type": "tag"} for t in tags]',
     'return [{"name": branch, "type": "branch"}]'),
    ("apply: regra de branch existente duplicada", APPLY,
     'add = [p for p in wanted if (p["name"], p["type"]) not in have]', "add = wanted"),
    ("apply: protected branches trocado por regras", APPLY, 'elif policy["protected_branches"]:', "elif False:"),
    ("apply: regras ilegíveis escritas mesmo assim", APPLY,
     "if not listed.ok or not isinstance(listed.data, dict):\n            return None, (f'environment",
     "if False:\n            return None, (f'environment"),
    ("apply: falha numa regra do ambiente não para", APPLY,
     "                persist(record)\n                return record\n            data =",
     "                persist(record)\n                continue\n            data ="),
    ("undo: regras somem de ambiente que fica", APPLY,
     'if action["environment_change"] == "created":\n                continue', 'if False:\n                continue'),
    ("undo: apaga regra alterada pelo mantenedor", APPLY,
     'if policy.get("name") != action["name"] or (policy.get("type") or "branch") != action["policy_type"]:',
     "if False:"),
    ("undo: aceita regra de outro ambiente", APPLY,
     'action.get("environment") != ENVIRONMENT or action.get("policy_type")', 'False or action.get("policy_type")'),
    ("check: branch sem proteção clássica conta como não lido", READ, "elif no_classic_protection(detail) or", "elif False or"),
    ("check: qualquer 404 da proteção clássica vira sem proteção", READ,
     'return result.status == 404 and "branch not protected" in (result.error or "").lower()',
     "return result.status == 404"),
    ("check: 404 de workflows sem prova vira sem workflows", READ,
     "if directory.status == 404 and not listed_from_dir and self.contents_readable(ref):",
     "if directory.status == 404 and not listed_from_dir:"),
    ("check: prova de conteúdo aceita qualquer resposta", READ,
     "return root.ok and isinstance(root.data, list)", "return True"),
    ("check: 404 de workflows vira sem workflows mesmo com workflow listado", READ,
     "if directory.status == 404 and not listed_from_dir and self.contents_readable(ref):",
     "if directory.status == 404 and self.contents_readable(ref):"),
    ("check: fork de collaborator vale em organização", CAP,
     'collaborator_fork = (repo.get("owner_type") == "User" and repo.get("visibility") == "private"',
     'collaborator_fork = (repo.get("visibility") == "private"'),
    ("check: fork de collaborator sem allow_forking", CAP,
     'and repo.get("allow_forking") is True and role == "write")', 'and role == "write")'),
    ("check: secrets citam a tabela de papéis", CAP,
     'doc_ev(DOC_REST_SECRETS, "Authenticated users must', 'doc_ev(DOC_ROLES, "Authenticated users must'),
    ("check: repo privado volta a recomendar no role", REC,
     "    elif not public:\n        # Never", "    elif False:\n        # Never"),
    ("check: papel que não existe conta em repo privado", REC,
     'if not public and availability[role]["grantable"] is not True:', "if False:"),
    ("check: repo privado com a nota de repo público", REC,
     'if not public and availability["write"]["grantable"] is True:', "if False:"),
    ("check: publicação não confirmada some do risco", REC, "if maybe:\n", "if False:\n"),
    ("check: item desconhecido vira afirmação no risco", REC,
     'maybe.append(unconfirmed_text or f"{text} (not confirmed)")', "confirmed.append(text)"),
    ("check: item desconhecido sem o marcador", REC, 'f"{text} (not confirmed)"', "text"),
    ("check: regra simulada da branch some com as regras não lidas", REC,
     'if "default_branch_ruleset" in ids and (rulesets is None', 'if False and (rulesets is None'),
    ("check: aprovação ignora a regra simulada", CAP,
     '    simulated = _simulated_branch_rule(snapshot, role)\n    if simulated:\n        return "no", [simulated], []\n'
     '    push_status', "    push_status"),
    ("plano: texto do 403 de plano ignorado", API,
     'return result.status == 403 and bool(_PLAN_TEXT.search(result.error or ""))', "return False"),
    ("plano: texto de plano vale fora do 403", API,
     'return result.status == 403 and bool(_PLAN_TEXT.search(result.error or ""))',
     'return bool(_PLAN_TEXT.search(result.error or ""))'),
    ("plano: ausência por plano vale em repo público", READ,
     "if feature is None or self.public or not plan_limited(result):", "if feature is None or not plan_limited(result):"),
    ("plano: rulesets fora do plano continuam não lidos", READ,
     'return [] if self.has_plan_limit("rulesets") else None', "return None"),
    ("plano: regras da branch fora do plano continuam não lidas", READ,
     "if rules.ok else [] if no_rules else None),", "if rules.ok else None),"),
    ("plano: 403 de plano em outra leitura perde a marca", READ,
     'item["plan"] = True  # the plan lacks', 'pass  # the plan lacks'),
    ("plano: revisor de environment vale no Free privado", CAP,
     'if (environment["reviewers"] or environment.get("branch_policy")) and on_free_private(snapshot):',
     "if False:"),
    ("plano: proteções fora do plano sugeridas como aplicáveis", REC,
     "if not on_free_private(snapshot):\n        return {}", "if True:\n        return {}"),
    ("plano: proteção fora do plano entra na simulação", REC,
     "after = analyze(apply_hardening(snapshot, available(plan)))", "after = analyze(apply_hardening(snapshot, plan))"),
    ("plano: efeito medido para proteção fora do plano", REC,
     '            item["effects"] = []\n            continue\n', '            pass\n'),
    ("plano: unknown_reason plan vira needs_admin", "ajar/output.py",
     'if all(plan):\n            return "plan"', 'if all(plan):\n            return "needs_admin"'),
    ("plano: relatório mostra a proteção fora do plano como as outras", REPORT,
     'if change.get("available") is False:  # never offered', "if False:  # never offered"),
    ("plano: 403 de plano contado como falta de admin", REPORT,
     'forbidden = [item for item in result["unread"] if item.get("status") == 403 and not item.get("plan")]',
     'forbidden = [item for item in result["unread"] if item.get("status") == 403]'),
    ("apply: proteção fora do plano tentada mesmo assim", APPLY,
     'blocked_ids = {item["id"] for item in blocked}', "blocked_ids = set()"),
    ("apply: nada aplicável no plano não recusa", APPLY,
     "if blocked and not steps:\n        return plan_refusal", "if False:\n        return plan_refusal"),
    ("apply: plano parcial não lista o que fica de fora", "ajar/apply_report.py",
     'if plan.get("not_on_plan"):  # last', "if False:  # last"),
    ("plano: write liberado só confirmando o desconhecido", REC,
     "if precondition:\n        # The protections", "if False:\n        # The protections"),
    ("plano: condição não diz o que write faria", REC,
     'if status_after.get(cap_id) == "yes"]', "if False]"),
    ("plano: frase do topo diz só que faltou ler", "ajar/output.py",
     'if pre and rec["decision"] == "confirm_first":', "if False:"),
    ("plano: mudanças obrigatórias dizem none", REPORT,
     'elif rec.get("plan_precondition"):  # "none"', 'elif False:  # "none"'),
    ("undo: regras do ambiente apagado ficam pendentes", APPLY,
     'for index in [step["index"], *step.get("also", [])]:', 'for index in [step["index"]]:'),
    ("servidor: texto com cara de token passa sem tarja", "ajar/server/github_http.py",
     'return _TOKEN_LIKE.sub("[redacted]", text)[:200]', "return text[:200]"),
    ("painel --summary: fora do esperado conta como dentro", "tools/run_panel.py",
     'within = [c for c in judged if c["verdict"] in c["expected_attention"]]', "within = list(judged)"),
    ("painel --summary: caso sem esperado entra na conta", "tools/run_panel.py",
     'judged = [c for c in cases_ if c.get("expected_attention")]',
     'judged = [dict(c, expected_attention=c.get("expected_attention") or [c["verdict"]]) for c in cases_]'),
    ("painel --summary: índice ilegível sai com 0", "tools/run_panel.py",
     'print(f"Cannot read the panel index {path.name}: {type(exc).__name__}")\n        return 1',
     'print(f"Cannot read the panel index {path.name}: {type(exc).__name__}")\n        return 0'),
    ("painel --summary: aceita junto com --build", "tools/run_panel.py",
     "if args.collect or args.build or args.live:\n            parser.error", "if False:\n            parser.error"),
]


# Everything the suite reads (tests/test_site_panel.py, tools/ and the site's panel data; tests/test_server.py,
# which runs only with FastAPI (.venv), the whole site and app.py). The copy has none of the files that stay out
# of the public copy (CLAUDE.md, results/, docs/deploy.md, docs/publishing.md, web/prototypes/), so a run here
# measures the same suite the public repository will have.
COPY_DIRS = ("ajar", "tests", "docs", "data", "tools", "web/site")
COPY_FILES = ("pyproject.toml", "README.md", "app.py")
PRIVATE_DOCS = ("deploy.md", "publishing.md")


def _copy(work: Path) -> Path:
    work.mkdir()
    for name in COPY_DIRS:
        ignore = ["__pycache__", "node_modules", *(PRIVATE_DOCS if name == "docs" else ())]
        shutil.copytree(ROOT / name, work / name, ignore=shutil.ignore_patterns(*ignore))
    for name in COPY_FILES:
        shutil.copy(ROOT / name, work / name)
    return work


def suite_passes(cwd: Path) -> bool:
    proc = subprocess.run([sys.executable, "-m", "unittest", "discover", "-s", "tests", "-t", "."],
                          cwd=cwd, capture_output=True, text=True)
    return proc.returncode == 0


def main() -> int:
    """`--only TEXT` runs only the mutations whose label contains TEXT (for example: --only apply: --only undo:)."""
    args = sys.argv[1:]
    only = [args[i + 1] for i, a in enumerate(args[:-1]) if a == "--only"]
    selected = [m for m in MUTATIONS if not only or any(text in m[0] for text in only)]
    if not suite_passes(ROOT):
        print("A suíte não passa sem mutação; nada foi medido.")
        return 1
    problems = 0
    with tempfile.TemporaryDirectory() as tmp:
        # The copy must pass on its own before any mutation counts: a copy missing a file the suite reads
        # would fail every time, and every mutation would look detected.
        if not suite_passes(_copy(Path(tmp) / "baseline")):
            print("A suíte não passa na cópia sem mutação (falta arquivo na cópia?); nada foi medido.")
            return 1
        for index, (label, relative, old, new) in enumerate(selected, start=1):
            work = _copy(Path(tmp) / str(index))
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
    print(f"{len(selected) - problems}/{len(selected)} mutações detectadas")
    return 1 if problems else 0


if __name__ == "__main__":
    sys.exit(main())
