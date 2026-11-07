"""Plain-text report. Lists only; statements are about the configuration."""
from __future__ import annotations

from .capabilities import ROLES

STATUS = {"yes": "SIM", "no": "NÃO", "gated": "SÓ COM APROVAÇÃO", "unknown": "DESCONHECIDO (não conta como seguro)"}
DECISION = {
    "grant_now": "pode conceder o menor papel que cobre o pedido",
    "confirm_first": "o menor papel que cobre o pedido depende de confirmar dados não lidos",
    "harden_first": "o menor papel que cobre o pedido alcança credencial ou publicação: mudar a configuração antes",
    "no_role_confirmed": "nenhum papel teve cobertura confirmada",
    "unreadable": "o repositório não pôde ser lido",
}


def evidence_line(evidence: dict) -> str:
    detail = f" — {evidence['detail']}" if evidence.get("detail") else ""
    if evidence["kind"] == "file":
        return f"{evidence['path']}:{evidence['line']}{detail}"
    if evidence["kind"] == "api":
        return f"{evidence['endpoint']}{detail}"
    return f"{evidence['url']}{detail}"


def _unique(items):
    seen, result = set(), []
    for item in items:
        line = evidence_line(item)
        if line not in seen:
            seen.add(line)
            result.append(line)
    return result


def render_analysis(analysis: dict) -> str:
    if not analysis["readable"]:
        lines = ["Repositório não lido."]
    else:
        lines = [f"# {analysis['repo']} (dono: {analysis['owner_type']})"]
        for role in ROLES:
            availability = analysis["role_availability"][role]
            suffix = f" — {availability['note']}" if availability["note"] else ""
            lines.append(f"\n## {role}{suffix}")
            for cap in analysis["capabilities"][role]:
                lines.append(f"- {cap['summary']}: {STATUS[cap['status']]}")
                for detail in cap["details"]:
                    lines.append("  - detalhe: " + ", ".join(f"{k}={v}" for k, v in detail.items()))
                for note in cap["notes"]:
                    lines.append(f"  - nota: {note}")
                for line in _unique(cap["evidence"]):
                    lines.append(f"  - evidência: {line}")
        lines.append("\n## Alertas")
        lines += [f"- {a['message']}" for a in analysis["alerts"]] or ["- nenhum"]
    lines.append("\n## Não foi possível ler")
    lines += [f"- não foi possível ler: {u['what']} ({u['endpoint']} → {u['status'] or 'sem status'}: {u['reason']})"
              for u in analysis["unread"]] or ["- nada"]
    return "\n".join(lines)


def render_recommendation(rec: dict) -> str:
    lines = [f"\n# Recomendação para o pedido: \"{rec['request']}\"",
             f"- decisão: {DECISION[rec['decision']]}"]
    if rec["decision"] == "unreadable":
        return "\n".join(lines)
    lines.append(f"- menor papel que cobre tudo: {rec['smallest_role_covering_request']}")
    lines.append(f"- recomendado agora: {rec['recommended_now']}")
    if rec["recommended_after_condition"]:
        lines.append(f"- passa para {rec['recommended_after_condition']} se: {rec['upgrade_condition']}")
    if rec["availability_note"]:
        lines.append(f"- atenção: {rec['availability_note']['text']}")
    lines.append("\n## O que o recomendado agora desbloqueia aqui")
    lines += [f"- {u['summary']}: {STATUS[u['status']]}" for u in rec["unlocks_now"]]
    lines.append("\n## O que fica com o mantenedor por enquanto")
    lines += [f"- {t}" for t in rec["tasks_left_with_maintainer"]] or ["- nada do pedido"]
    if rec["smallest_role_covering_request"]:
        lines.append(f"\n## O que {rec['smallest_role_covering_request']} desbloqueia aqui, além do pedido")
        lines += [f"- {u['summary']}: {STATUS[u['status']]}" for u in rec["larger_role_unlocks"]]
    lines.append("\n## O que trava um papel maior")
    if rec["what_blocks_larger_role"]:
        for block in rec["what_blocks_larger_role"]:
            lines.append(f"- {block['summary']}: {STATUS[block['status']]}")
            lines += [f"  - evidência: {line}" for line in _unique(block["evidence"])]
    else:
        lines.append("- nada confirmado nem desconhecido")
    lines.append("\n## Mudanças de configuração (simuladas; nada foi ligado)")
    for change in rec["config_changes"]:
        kind = "obrigatória para o papel maior" if change["required"] else "reduz o risco"
        lines.append(f"- [{kind}] {change['text']}")
        lines += [f"  - efeito: {e['summary']}: {STATUS[e['before']]} → {STATUS[e['after']]}" for e in change["effects"]]
        lines += [f"  - limite: {change['limit']}"] if change.get("limit") else []
        lines += [f"  - evidência: {line}" for line in _unique(change["evidence"])]
    if not rec["config_changes"]:
        lines.append("- nenhuma")
    if rec["smallest_role_covering_request"]:
        lines.append(f"\n## Risco que sobra em {rec['smallest_role_covering_request']} com todas as mudanças")
        lines.append(f"- {rec['residual_risk'] or 'nenhum calculado'}")
    sim = rec["simulation_after_changes"]
    if sim:
        lines.append("\n## Simulação das mudanças (só no cálculo; nada foi alterado)")
        lines.append(f"- papel simulado: {sim['role']}")
        for cap_id, before in sim["status_before"].items():
            lines.append(f"- {cap_id}: {STATUS[before]} → {STATUS[sim['status_after'][cap_id]]}")
        if sim["fully_verified"]:
            lines.append("- resultado: nenhum risco alto restante")
        else:
            lines += [f"- ainda em aberto: {item['summary']}: {STATUS[item['status']]}" for item in sim["still_open"]]
    if rec["open_reads"]:
        lines.append("\n## Confirmar à mão (não lido por este token)")
        lines += [f"- {item}" for item in rec["open_reads"]]
    lines.append("\n## Fora do alcance desta leitura")
    lines += [f"- {item}" for item in rec["not_visible"]]
    return "\n".join(lines)
