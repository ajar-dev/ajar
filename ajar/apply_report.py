"""Terminal text for `apply` and `undo`, in English. Logins and secret values never appear here."""
from __future__ import annotations

from .apply import IMMUTABLE_CONFIRM, confirm_text, undo_confirm_text
from .report import sanitize


def _step_lines(number: int, step: dict) -> list[str]:
    return [f"{number}. {sanitize(step['what'][0].upper() + step['what'][1:])}.",
            f"   Why: {sanitize(step['why'])}.",
            f"   API: {step['method']} /{step['path']}" + "".join(
                f"\n   API: POST /{step['path']}/deployment-branch-policies ({p['type']} {sanitize(p['name'])})"
                for p in step.get("policies") or []),
            f"   Reversible: {sanitize(step['reversible_text'])}."]


def render_plan(plan: dict) -> str:
    repo = plan["repo"]
    rec = plan["before"]["recommendation"]
    lines = [f"Plan for {repo} (intent {plan['intent']}; from the check's recommendation: "
             f"{sanitize(rec['recommended_now'])} now, {rec['smallest_role'] or 'no role'} covers the request).", ""]
    number = 0
    if plan["steps"]:
        lines.append("Changes, sent in this order after you confirm:")
        for step in plan["steps"]:
            number += 1
            lines += _step_lines(number, step)
    elif plan.get("not_on_plan"):  # "none needed" would read as if nothing else were missing
        lines.append("Changes: none that this GitHub plan allows here besides what is listed below.")
    else:
        lines.append("Changes: none needed besides what is listed below.")
    if plan["immutable"]:
        number += 1
        lines += ["", "Asked separately, after the changes above (not fully reversible):" if plan["steps"]
                  else "Asked on its own (not fully reversible):"]
        lines += _step_lines(number, plan["immutable"])
    for warning in plan.get("warnings") or []:
        lines += ["", f"Warning: {sanitize(warning)}."]
    if plan["skipped"]:
        lines += ["", "Skipped:"]
        lines += [f"- {sanitize(item['text'])}" for item in plan["skipped"]]
    if plan["manual"]:
        lines += ["", "After applying:"] + render_manual(plan["manual"], None, planned=True)
    if plan.get("not_on_plan"):  # last, so it is what sits right above the confirmation
        lines += [""] + not_on_plan_lines(plan)
    return "\n".join(lines)


def not_on_plan_lines(plan: dict) -> list[str]:
    """What will NOT be applied because this GitHub plan does not allow it here, with the plan it needs."""
    lines = ["NOT APPLIED: not available on this GitHub plan here, so Ajar will not try them:"]
    lines += [f"- {sanitize(item['name'])}: {sanitize(item['plan_note'])}" for item in plan["not_on_plan"]]
    pre = plan["before"]["recommendation"].get("plan_precondition")
    if pre:
        role = plan["before"]["recommendation"]["smallest_role"]
        lines.append(f"Without them, {role} stays unprotected here even after this apply"
                     + (f": it could still {sanitize(pre['could'])}." if pre["could"] else "."))
    return lines


def confirm_prompt(plan: dict) -> str:
    count = len(plan["steps"])
    return (f'Type "{confirm_text(plan["repo"])}" to send the {count} change{"s" if count != 1 else ""} above '
            "(anything else cancels): ")


IMMUTABLE_WARNING = ("Immutable releases cannot be fully undone: every release published while it is on stays "
                     "immutable for good, even after it is turned off.")


def immutable_prompt() -> str:
    return f'Type "{IMMUTABLE_CONFIRM}" to turn it on (anything else leaves it off): '


def _action_line(action: dict) -> str:
    if action["type"] == "ruleset":
        verb = "created" if action["change"] == "created" else "reset"
        rid = f" (id {action['ruleset_id']})" if action.get("ruleset_id") is not None else ""
        return f'- {verb} ruleset "{sanitize(action["name"])}"{rid}'
    if action["type"] == "environment":
        verb = "created environment" if action["change"] == "created" else "added you as required reviewer to environment"
        return f'- {verb} "{sanitize(action["name"])}"'
    if action["type"] == "deployment_policy":
        return f'- allowed {action["policy_type"]} {sanitize(action["name"])} to deploy to environment "{sanitize(action["environment"])}"'
    return "- turned on immutable releases"


def render_applied(record: dict) -> list[str]:
    lines = ["Applied:"] + ([_action_line(a) for a in record["actions"]] or ["- nothing"])
    return lines


def render_failure(record: dict, undo_path: str, prog: str) -> list[str]:
    failed = record["failed"]
    status = f"HTTP {failed['status']}" if failed.get("status") else "no HTTP status"
    lines = [f"STOPPED: {failed['endpoint']} failed ({status}: {sanitize(failed.get('error') or 'unknown error')}).",
             "Nothing after it was sent."]
    if failed.get("unexpected"):
        lines.append("GitHub answered, but not with what that call returns when it works, so Ajar cannot say whether it "
                     "went through: look at the repository settings (Rules, Environments) before trying again. "
                     "The undo file does not include it.")
    elif failed.get("uncertain"):
        lines.append("GitHub gave no answer to that call, so it may have gone through anyway: look at the repository "
                     "settings (Rules, Environments) before trying again. The undo file does not include it.")
    if record["actions"]:
        lines += render_applied(record)
        lines.append(f"To revert what was done: {prog} undo {undo_path}")
    else:
        lines.append("Nothing was changed.")
    return lines


def render_manual(manual: dict, patch_path: str | None, planned: bool = False) -> list[str]:
    env = manual["environment"]
    jobs = ", ".join(manual["jobs"]) or "the job that holds the credential"
    lines = ["Left to you (Ajar does not touch workflow files or secrets, and never reads a secret value):"]
    steps = []
    if not manual["only_workflow_token"] and manual["secrets"]:
        names = ", ".join(manual["secrets"])
        steps.append(f'Recreate {names} as a secret of environment "{env}" (Settings > Environments > {env} > '
                     "Add environment secret), with the same value.")
    steps.append(f'Point {jobs} at the environment: add "environment: {env}" to the job.')
    if not manual["only_workflow_token"] and manual["secrets"]:
        steps.append(f"Once a run through the environment works, delete the repository secret "
                     f"{', '.join(manual['secrets'])} (Settings > Secrets and variables > Actions).")
    lines += [f"{n}. {sanitize(text)}" for n, text in enumerate(steps, start=1)]
    step = 2 if len(steps) > 1 else 1
    if patch_path:
        lines.append(f"Suggested workflow patch for step {step}: {patch_path}")
        lines.append("  Review it first; Ajar never applies it. To use it, from your clone: git apply <that file>")
    elif planned and manual["patch"]["text"]:
        lines.append(f"A suggested workflow patch for step {step} is written to a local file after applying; "
                     "Ajar never applies it.")
    for note in manual["patch"]["left_to_maintainer"]:
        lines.append(f"  Not in the patch: {sanitize(note)}")
    return lines


def render_compare(comparison: dict) -> list[str]:
    lines = ["Before -> after (the check ran again):"]
    if comparison["changed"]:
        lines += [f"- {c['role']}: {sanitize(c['summary'])}: {c['before']} -> {c['after']}" for c in comparison["changed"]]
    else:
        lines.append("- no status changed in the report")
    if comparison["recommended_before"] != comparison["recommended_after"]:
        lines.append(f"- recommended now: {sanitize(comparison['recommended_before'])} -> "
                     f"{sanitize(comparison['recommended_after'])}")
    if comparison["still_open"]:
        for item in comparison["still_open"]:
            lines.append(f"Still open: {item['role']} can {sanitize(item['summary'])} ({item['status']}).")
        lines += [f"  Why: {sanitize(reason)}." for reason in comparison["reasons"]]
    else:
        lines.append("No role reaches a credential without an approval step any more.")
    return lines


def render_undo_plan(undo: dict) -> str:
    lines = [f"Undo for {undo['repo']}:"]
    if undo["steps"]:
        for number, step in enumerate(undo["steps"], start=1):
            lines.append(f"{number}. {sanitize(step['what'])}.")
            lines.append(f"   API: {step['method']} /{step['path']}")
            if step.get("warning"):
                lines.append(f"   Warning: {IMMUTABLE_WARNING}")
    else:
        lines.append("Nothing to send.")
    for note in undo["notes"]:
        lines.append(f"- {sanitize(note['text'])}.")
    return "\n".join(lines)


def undo_prompt(undo: dict) -> str:
    return f'Type "{undo_confirm_text(undo["repo"])}" to send the undo above (anything else cancels): '


def render_undo_result(record: dict) -> list[str]:
    failed = record.get("undo_failed")
    if failed:
        status = f"HTTP {failed['status']}" if failed.get("status") else "no HTTP status"
        return [f"STOPPED: {failed['endpoint']} failed ({status}: {sanitize(failed.get('error') or 'unknown error')}).",
                "Nothing after it was sent. Run the same undo again to continue; what was undone is marked in the file."]
    if record.get("undone_at"):
        return ["Undone: everything Ajar did in this apply is reverted."]
    return ["Undo finished; some items were left as they are (see above)."]
