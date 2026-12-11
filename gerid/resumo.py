"""Resumo do dia em Markdown (saida/resumo_AAAA-MM-DD.md) + planilha CSV com tudo."""
from __future__ import annotations

import csv
from datetime import date

from . import config
from .modelos import Requerimento

ROTULOS = {"exigencia": "Em exigencia", "analise": "Em analise", "concedido": "Concedido",
           "indeferido": "Indeferido", "cancelado": "Cancelado", "concluido": "Concluido",
           "outro": "Outro", "desconhecido": "Sem status"}


def _linha(r: Requerimento) -> str:
    nome = r.requerente or "-"
    return f"| {r.protocolo} | {nome} | {r.servico or '-'} | {r.status or '-'} |"


def montar(reqs: list[Requerimento], mudancas: dict | None = None, hoje: date | None = None) -> str:
    hoje = hoje or date.today()
    mudancas = mudancas or {}
    exig = sorted([r for r in reqs if r.categoria == "exigencia"],
                  key=lambda r: (r.dias_restantes(hoje) is None, r.dias_restantes(hoje) or 0))
    urgentes = [r for r in exig if r.dias_restantes(hoje) is not None and r.dias_restantes(hoje) <= config.ALERTA_DIAS]

    out = [f"# GERID - resumo de {hoje.strftime('%d/%m/%Y')}", ""]
    contagem = {}
    for r in reqs:
        contagem[r.categoria] = contagem.get(r.categoria, 0) + 1
    out.append(f"**{len(reqs)} requerimento(s)**: " + ", ".join(
        f"{ROTULOS.get(k, k)} {v}" for k, v in sorted(contagem.items(), key=lambda x: -x[1])))
    out.append("")

    if urgentes:
        out += [f"## URGENTE - exigencia vencendo em ate {config.ALERTA_DIAS} dias", ""]
        for r in urgentes:
            d = r.dias_restantes(hoje)
            quando = "VENCIDA" if d < 0 else ("vence HOJE" if d == 0 else f"faltam {d} dia(s)")
            est = " (estimado)" if r.prazo_estimado else ""
            out.append(f"- **{r.protocolo}** - {r.requerente or '-'} - {r.servico or '-'} - prazo {r.prazo_calculado}{est} - **{quando}**")
        out.append("")

    out += ["## Exigencias em aberto", ""]
    if exig:
        out += ["| Protocolo | Requerente | Servico | Prazo | Dias |", "|---|---|---|---|---|"]
        for r in exig:
            d = r.dias_restantes(hoje)
            prazo = (r.prazo_calculado or "?") + (" *" if r.prazo_estimado else "")
            out.append(f"| {r.protocolo} | {r.requerente or '-'} | {r.servico or '-'} | {prazo} | {'' if d is None else d} |")
        if any(r.prazo_estimado for r in exig):
            out.append("")
            out.append(f"\\* prazo estimado ({config.PRAZO_EXIGENCIA_DIAS} dias da ultima movimentacao) - conferir no sistema.")
    else:
        out.append("Nenhuma exigencia em aberto.")
    out.append("")

    if mudancas.get("mudaram"):
        out += ["## Mudaram de status desde a ultima leitura", "", "| Protocolo | Requerente | De | Para |", "|---|---|---|---|"]
        for r, antes in mudancas["mudaram"]:
            out.append(f"| {r.protocolo} | {r.requerente or '-'} | {antes or '-'} | **{r.status}** |")
        out.append("")
    if mudancas.get("novos"):
        out += ["## Novos requerimentos", "", "| Protocolo | Requerente | Servico | Status |", "|---|---|---|---|"]
        out += [_linha(r) for r in mudancas["novos"]]
        out.append("")
    if mudancas.get("sumiram"):
        out += ["## Nao apareceram nesta leitura (conferir)", ""]
        out += [f"- {p}" for p in mudancas["sumiram"]]
        out.append("")
    if mudancas.get("primeira_vez"):
        out += ["_Primeira leitura: a partir da proxima o resumo mostra o que mudou._", ""]

    decididos = [r for r in reqs if r.categoria in ("concedido", "indeferido")]
    if decididos:
        out += ["## Decididos (concedidos / indeferidos)", "", "| Protocolo | Requerente | Servico | Status |", "|---|---|---|---|"]
        out += [_linha(r) for r in decididos]
        out.append("")

    out += ["---", "Leitura automatica. O robo NAO protocola nem cumpre exigencia: tudo passa pela advogada."]
    return "\n".join(out) + "\n"


def salvar(reqs: list[Requerimento], mudancas: dict | None = None, hoje: date | None = None):
    hoje = hoje or date.today()
    config.garantir_pastas()
    md = config.PASTA_SAIDA / f"resumo_{hoje.isoformat()}.md"
    md.write_text(montar(reqs, mudancas, hoje), encoding="utf-8")
    planilha = config.PASTA_SAIDA / f"requerimentos_{hoje.isoformat()}.csv"
    with planilha.open("w", newline="", encoding="utf-8-sig") as f:
        w = csv.writer(f, delimiter=";")
        w.writerow(["protocolo", "requerente", "cpf", "servico", "status", "categoria", "data_entrada",
                    "ultima_atualizacao", "prazo", "prazo_estimado", "dias_restantes", "unidade"])
        for r in sorted(reqs, key=lambda x: (x.categoria != "exigencia", x.protocolo)):
            w.writerow([r.protocolo, r.requerente, r.cpf, r.servico, r.status, r.categoria, r.data_entrada,
                        r.ultima_atualizacao, r.prazo_calculado, "sim" if r.prazo_estimado else "",
                        r.dias_restantes(hoje) if r.prazo_calculado else "", r.unidade])
    return md, planilha
