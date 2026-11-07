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
CAP, REC, READ, PARSE = (f"effperm/{n}.py" for n in ("capabilities", "recommend", "reader", "workflow_parser"))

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
     'if push_status == "yes":\n        return "yes", evidence, ["o push direto',
     'if False:\n        return "yes", evidence, ["o push direto'),
    ("gatilho sem filtro só testa tag de versão", CAP,
     "return [DEFAULT_TAG_PROBE, PROBE_TAG]  # no filter", "return [DEFAULT_TAG_PROBE]  # no filter"),
    ("ruleset de v* impede qualquer release", CAP, 'if state == "open":\n        return "yes", evidence, ["os anexos',
     'if False:\n        return "yes", evidence, ["os anexos'),
    ("sem tags conta como bloqueado", CAP, 'return "unknown", evidence, ["a doc não confirma', 'return "no", evidence, ["a doc não confirma'),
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
    ("ruleset simulado cobre todas as tags", REC, '"include": [f"refs/tags/{p}" for p in version_tag_patterns(result)]', '"include": ["~ALL"]'),
    ("risco que sobra some", REC, 'return f"{role} ainda pode " + "; ".join(parts) + "." if parts else None', "return None"),
    ("nota de conta pessoal some", REC, 'if availability["triage"]["grantable"] is not True:', "if False:"),
    ("404 em immutable vira desligado", READ, "if immutable.ok:\n", "if immutable.ok or immutable.status == 404:\n"),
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
            for name in ("effperm", "tests", "results"):
                shutil.copytree(ROOT / name, work / name, ignore=shutil.ignore_patterns("__pycache__"))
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
