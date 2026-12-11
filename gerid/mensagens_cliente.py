"""Rascunhos de WhatsApp ao segurado quando o status do requerimento muda.

NUNCA ENVIA. Gera o texto para a equipe revisar, aprovar e enviar pelo proprio WhatsApp.

- gerar(mudancas, hoje=None) -> list[dict]
    mudancas = retorno de estado.comparar_e_salvar {novos, mudaram[(req, status_antigo)], sumiram}
- salvar(lista, hoje=None) -> Path
    grava saida/rascunhos_AAAA-MM-DD.md (agrupado por cliente, para leitura)
    e saida/rascunhos_AAAA-MM-DD.json (lista estruturada para o sistema)

Variaveis de ambiente:
- ESCRITORIO_ASSINATURA: assinatura no fim de cada mensagem (padrao "Equipe Alves Carneiro Advocacia")

Textos editaveis: gerid/mensagens_modelos.json (limite de 'em analise' em analise_longa_dias).
Exigencia NAO e tratada aqui (fica em gerid/exigencias.py).
"""
from __future__ import annotations

import json
import os
import re
from datetime import date
from pathlib import Path

from . import config
from .modelos import Requerimento, ler_data, sem_acento

ARQ_MODELOS = Path(__file__).resolve().parent / "mensagens_modelos.json"
ASSINATURA_PADRAO = "Equipe Alves Carneiro Advocacia"

# termos que indicam perícia/avaliação; se vierem junto de "realizada/concluida" nao e mais agendamento
PALAVRAS_PERICIA = ("pericia", "avaliacao", "exame medico")
PALAVRAS_PERICIA_FEITA = ("realizad", "concluid", "encerrad")
NOMES_EVENTOS = {
    "protocolado": "Protocolado",
    "analise_longa": "Em análise há muito tempo",
    "pericia": "Perícia / avaliação",
    "concedido": "Concedido",
    "indeferido": "Indeferido",
    "cancelado": "Cancelado",
}
_HORA = re.compile(r"\b\d{1,2}:\d{2}\b")


def _modelos() -> dict:
    return json.loads(ARQ_MODELOS.read_text(encoding="utf-8"))


def _assinatura() -> str:
    return os.getenv("ESCRITORIO_ASSINATURA", "").strip() or ASSINATURA_PADRAO


def primeiro_nome(nome: str) -> str:
    partes = (nome or "").split()
    return partes[0].capitalize() if partes else ""


def _extras_com(extras: dict, palavras: tuple[str, ...]):
    for chave, valor in (extras or {}).items():
        if valor and any(p in sem_acento(chave) for p in palavras):
            yield str(valor).strip()


def _e_pericia(r: Requerimento) -> bool:
    texto = sem_acento(r.status)
    if any(p in texto for p in PALAVRAS_PERICIA_FEITA):
        return False
    if any(p in texto for p in PALAVRAS_PERICIA):
        return True
    return any(True for _ in _extras_com(r.extras, ("pericia", "avaliacao")))


def _data_pericia(r: Requerimento, hoje: date) -> date | None:
    candidatos = list(_extras_com(r.extras, ("pericia", "avaliacao", "agend", "convoc"))) + [r.status]
    for valor in candidatos:
        d = ler_data(valor)
        if d:
            return d if d >= hoje else None
    return None


def _hora_pericia(r: Requerimento) -> str:
    candidatos = list(_extras_com(r.extras, ("pericia", "avaliacao", "agend", "hora"))) + [r.status]
    for valor in candidatos:
        m = _HORA.search(valor or "")
        if m:
            return m.group(0)
    return ""


def _local_pericia(r: Requerimento) -> str:
    for valor in _extras_com(r.extras, ("local", "endereco", "agencia", "aps")):
        return valor
    return (r.unidade or "").strip()


def _dias_em_analise(r: Requerimento, hoje: date) -> int | None:
    d = ler_data(r.data_entrada) or ler_data(r.ultima_atualizacao)
    return (hoje - d).days if d else None


def evento_de(r: Requerimento, novo: bool, hoje: date, limite_dias: int) -> str | None:
    """Qual mensagem (se alguma) este requerimento pede. None = nao manda nada."""
    cat = r.categoria
    if cat in ("concedido", "indeferido", "cancelado"):
        return cat
    if cat == "exigencia":
        return None  # tratado em gerid/exigencias.py
    if _e_pericia(r):
        return "pericia"
    if cat == "analise":
        dias = _dias_em_analise(r, hoje)
        if dias is not None and dias >= limite_dias:
            return "analise_longa"
    if novo and cat in ("analise", "outro", "desconhecido"):
        return "protocolado"
    return None


def _renderizar(evento: str, r: Requerimento, hoje: date, modelos: dict, assinatura: str) -> str:
    chave = evento
    ctx = {
        "saudacao": "",
        "servico_txt": f" de {r.servico.lower()}" if r.servico else "",
        "protocolo": r.protocolo,
        "dias": "",
        "data_pericia": "",
        "hora_txt": "",
        "local_txt": "",
    }
    nome = primeiro_nome(r.requerente)
    ctx["saudacao"] = f"Oi, {nome}!" if nome else "Oi!"
    if evento == "analise_longa":
        ctx["dias"] = str(_dias_em_analise(r, hoje))
    if evento == "pericia":
        d = _data_pericia(r, hoje)
        if d:
            chave = "pericia_com_data"
            ctx["data_pericia"] = d.strftime("%d/%m/%Y")
            hora = _hora_pericia(r)
            ctx["hora_txt"] = f" às {hora}" if hora else ""
            local = _local_pericia(r)
            ctx["local_txt"] = f", em {local}" if local else ""
        else:
            chave = "pericia_sem_data"
    corpo = modelos["eventos"][chave].format_map(ctx)
    return f"{corpo}\n\n{assinatura}"


def gerar(mudancas: dict, hoje: date | None = None) -> list[dict]:
    """Um rascunho por requerimento que pede mensagem. Nada e enviado."""
    hoje = hoje or date.today()
    modelos = _modelos()
    limite = int(modelos.get("analise_longa_dias", 90))
    assinatura = _assinatura()
    anteriores = {r.protocolo: antes for r, antes in (mudancas.get("mudaram") or [])}
    itens = [(r, True) for r in (mudancas.get("novos") or [])]
    itens += [(r, False) for r, _ in (mudancas.get("mudaram") or [])]
    saida = []
    for r, novo in itens:
        evento = evento_de(r, novo, hoje, limite)
        if not evento:
            continue
        saida.append({
            "protocolo": r.protocolo,
            "evento": evento,
            "cliente": r.requerente,
            "status_anterior": "" if novo else (anteriores.get(r.protocolo) or ""),
            "status_atual": r.status,
            "texto": _renderizar(evento, r, hoje, modelos, assinatura),
            "aprovado": False,
            "enviado": False,
        })
    return saida


def _markdown(lista: list[dict], hoje: date) -> str:
    linhas = [f"# Rascunhos de mensagem ao cliente - {hoje.strftime('%d/%m/%Y')}", "",
              "> SOMENTE RASCUNHOS. Nada foi enviado. A equipe revisa, aprova e envia pelo WhatsApp.", ""]
    if not lista:
        linhas.append("Nenhuma mudança de status pede mensagem hoje.")
        return "\n".join(linhas) + "\n"
    por_cliente: dict[str, list[dict]] = {}
    for item in lista:
        por_cliente.setdefault(item["cliente"] or "(sem nome)", []).append(item)
    for cliente in sorted(por_cliente):
        linhas += [f"## {cliente}", ""]
        for item in por_cliente[cliente]:
            linhas += [
                f"### {NOMES_EVENTOS.get(item['evento'], item['evento'])} - protocolo {item['protocolo']}",
                f"Status: {item['status_anterior'] or '-'} -> {item['status_atual'] or '-'}",
                "",
                item["texto"],
                "",
                "- [ ] Aprovado   - [ ] Enviado",
                "",
            ]
    return "\n".join(linhas) + "\n"


def salvar(lista: list[dict], hoje: date | None = None) -> Path:
    """Grava saida/rascunhos_AAAA-MM-DD.md e .json. Devolve o caminho do .md."""
    hoje = hoje or date.today()
    pasta = config.PASTA_SAIDA
    pasta.mkdir(parents=True, exist_ok=True)
    base = f"rascunhos_{hoje.isoformat()}"
    (pasta / f"{base}.json").write_text(json.dumps(lista, ensure_ascii=False, indent=2), encoding="utf-8")
    caminho = pasta / f"{base}.md"
    caminho.write_text(_markdown(lista, hoje), encoding="utf-8")
    return caminho
