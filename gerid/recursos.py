"""Minuta de recurso ordinario ao CRPS para requerimentos indeferidos.

REGRA: nada e protocolado. Gera apenas um rascunho (MINUTA_RECURSO.md) na pasta do cliente,
para revisao humana. Nao sobrescreve uma minuta que ja exista (pode ter sido editada).
"""
from __future__ import annotations

import logging
import os
from datetime import date, datetime, timedelta
from pathlib import Path

from . import documentos
from .modelos import Requerimento, ler_data, sem_acento

log = logging.getLogger("gerid")

ARQ_MINUTA = "MINUTA_RECURSO.md"
PRAZO_PADRAO_DIAS = 30
AVISO = "> **MINUTA – REVISÃO OBRIGATÓRIA.** Rascunho gerado pelo robô. Não protocolado. Não enviar sem revisão da advogada."


def _dias_recurso() -> int:
    try:
        return int(os.getenv("PRAZO_RECURSO_DIAS", str(PRAZO_PADRAO_DIAS)))
    except ValueError:
        return PRAZO_PADRAO_DIAS


def _data_fmt(d: date | None) -> str:
    return d.strftime("%d/%m/%Y") if d else ""


def calcular_prazo(r: Requerimento, hoje: date | None = None) -> tuple[date | None, bool, date | None]:
    """Devolve (prazo, estimado, data_base).

    Base: extras["data_ciencia"] (informada, estimado=False); senao ultima_atualizacao (estimado=True).
    """
    base = ler_data(r.extras.get("data_ciencia"))
    estimado = False
    if base is None:
        base = ler_data(r.ultima_atualizacao)
        estimado = True
    if base is None:
        return None, True, None
    return base + timedelta(days=_dias_recurso()), estimado, base


def especies(r: Requerimento) -> list[str]:
    t = sem_acento(f"{r.servico} {r.extras.get('tipo', '')}")
    regras = [
        ("rural", ("rural", "segurado especial", "agricult", "safra")),
        ("bpc", ("bpc", "loas", "assistencial", "amparo social")),
        ("maternidade", ("maternidade",)),
        ("incapacidade", ("incapacidade", "auxilio-doenca", "auxilio doenca", "invalidez")),
        ("aposentadoria", ("aposentadoria",)),
    ]
    return [nome for nome, termos in regras if any(x in t for x in termos)]


TESES = {
    "rural": [
        "Início de prova material da atividade rural, contemporânea ao período controvertido, somada à prova testemunhal. "
        "Súmula 149/STJ: prova exclusivamente testemunhal não basta [CONFERIR].",
        "Tema 638/STJ (prova material da atividade rural) [CONFERIR teor antes de citar].",
        "Indicar a categoria (segurado especial, produtor, trabalhador rural) e o regime de economia familiar.",
    ],
    "bpc": [
        "Requisito de miserabilidade: critério de renda por pessoa do grupo familiar. "
        "Tema 185/STF (critério de renda per capita de 1/4 do salário mínimo) [CONFERIR].",
        "Demonstrar a deficiência ou a idade e a composição do grupo familiar, com estudo social/laudo se houver.",
    ],
    "maternidade": [
        "Comprovar o fato gerador (parto, adoção ou guarda) e a qualidade de segurada na data do fato [CONFERIR].",
        "Verificar a categoria da segurada (empregada, contribuinte individual, segurada especial) e a carência aplicável [CONFERIR].",
    ],
    "incapacidade": [
        "Impugnar a conclusão da perícia com laudo médico assistente, indicando a data de início da incapacidade (DII).",
        "Conferir qualidade de segurado e carência com o CNIS [CONFERIR].",
    ],
    "aposentadoria": [
        "Conferir tempo de contribuição e carência com o CNIS, e os vínculos não reconhecidos administrativamente.",
        "Indicar o período controvertido e a prova que o sustenta (documentos contemporâneos).",
    ],
    "generico": [
        "Ler a decisão de indeferimento no GERID e identificar o fundamento exato (ausência de prova, carência, qualidade de segurado etc.).",
        "Conferir o CNIS e as contribuições não consideradas.",
    ],
}


def _sintese(r: Requerimento) -> list[str]:
    motivo = str(r.extras.get("motivo_indeferimento") or "").strip()
    return [
        f"Requerimento {r.protocolo} ({r.servico or 'serviço não identificado'}), indeferido. Status na tela: {r.status or '-'}.",
        f"Motivo informado pelo sistema: {motivo}" if motivo
        else "Motivo do indeferimento: [PREENCHER – não localizado nos dados do robô; ler a decisão no GERID].",
    ]


def _minuta(r: Requerimento, prazo: date | None, estimado: bool, base: date | None, hoje: date) -> str:
    esp = especies(r)
    blocos_teses = []
    for e in esp or ["generico"]:
        blocos_teses += [f"### Tese – {e}", *[f"- {t}" for t in TESES[e]], ""]
    if prazo is None:
        prazo_txt = "não calculado (sem data de ciência nem última atualização). Confirmar no GERID."
        vencido = ""
    else:
        origem = "estimado a partir da última atualização da tela" if estimado else "a partir da data de ciência informada"
        prazo_txt = f"{_data_fmt(prazo)} ({origem}; {_dias_recurso()} dias corridos – contagem [CONFERIR] art. 305 do Decreto 3.048/99)"
        vencido = (f"\n> **ATENÇÃO: prazo estimado já vencido em {_data_fmt(prazo)}.** Verificar com a advogada "
                   "antes de qualquer providência.\n") if prazo < hoje else ""
    linhas = [
        f"# Minuta de recurso ordinário – protocolo {r.protocolo}",
        "",
        AVISO,
        "",
        f"Gerado em: {datetime.now():%d/%m/%Y %H:%M}",
        f"Data de ciência: {_data_fmt(base) or '[PREENCHER]'}",
        f"Prazo para recurso: {prazo_txt}",
        vencido,
        "## Endereçamento",
        "",
        "AO(À) PRESIDENTE DA JUNTA DE RECURSOS DO CONSELHO DE RECURSOS DA PREVIDÊNCIA SOCIAL (CRPS) [CONFERIR endereçamento e canal de protocolo].",
        "",
        "## Qualificação",
        "",
        "{{NOME}}, {{NACIONALIDADE}}, {{ESTADO_CIVIL}}, {{PROFISSAO}}, portador(a) do CPF {{CPF}} e RG {{RG}}, "
        "residente e domiciliado(a) à {{ENDERECO_COMPLETO}}, requerente do benefício {{NB_OU_PROTOCOLO}}, "
        "representado(a) por {{ADVOGADA}}, OAB {{OAB}}, conforme procuração anexa.",
        "",
        "## Síntese do indeferimento",
        "",
        *_sintese(r),
        "",
        "## Tópicos de tese",
        "",
        "Todos os pontos abaixo são rascunho. Antes de usar, a advogada deve conferir cada fundamento e a jurisprudência citada.",
        "",
        *blocos_teses,
        "## Pedidos",
        "",
        "a) Seja recebido e provido o presente recurso, para reformar a decisão de indeferimento;",
        "b) Seja concedido o benefício {{BENEFICIO}} desde a DER {{DER}};",
        "c) Sejam juntados os documentos anexos {{ANEXOS}};",
        "d) Protesta por todos os meios de prova admitidos em direito.",
        "",
        "{{LOCAL}}, {{DATA}}.",
        "",
        "{{ADVOGADA}} – OAB {{OAB}}",
        "",
        "## Alternativas para a advogada decidir (não é recomendação automática)",
        "",
        "- **Novo requerimento**: cabível se surgiram documentos ou fatos novos que não estavam no processo. Não substitui o recurso dentro do prazo [CONFERIR].",
        "- **Ação judicial**: avaliar após a decisão administrativa, a via mais rápida e a exigência de prévio requerimento administrativo conforme o tema vigente [CONFERIR].",
        "- Em qualquer caso, o prazo do recurso corre; decidir antes de vencer.",
        "",
    ]
    return "\n".join(linhas)


def preparar(reqs: list[Requerimento], hoje: date | None = None) -> list[dict]:
    """Para cada indeferido, calcula o prazo e cria MINUTA_RECURSO.md na pasta do cliente (se nao existir)."""
    hoje = hoje or date.today()
    saida: list[dict] = []
    for r in reqs:
        if r.categoria != "indeferido":
            continue
        prazo, estimado, base = calcular_prazo(r, hoje)
        pasta = documentos.pasta_do_cliente(r)
        arq = pasta / ARQ_MINUTA
        if arq.exists():
            log.info("%s: minuta de recurso ja existe, nao sobrescrevo (%s)", r.protocolo, arq)
        else:
            pasta.mkdir(parents=True, exist_ok=True)
            arq.write_text(_minuta(r, prazo, estimado, base, hoje), encoding="utf-8")
            log.info("%s: minuta de recurso criada em %s", r.protocolo, arq)
        saida.append({
            "protocolo": r.protocolo,
            "prazo_recurso": _data_fmt(prazo) or None,
            "estimado": estimado,
            "arquivo": str(arq),
        })
    return saida
