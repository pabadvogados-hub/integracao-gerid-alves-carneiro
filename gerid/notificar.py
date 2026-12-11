"""Avisos automaticos para a EQUIPE do escritorio. Nunca para cliente final.

Canais opcionais, configurados por variavel de ambiente (um canal sem config e pulado):
  (a) e-mail SMTP   : NOTIF_SMTP_HOST, NOTIF_SMTP_PORT (587; 465 = SSL), NOTIF_SMTP_USER, NOTIF_SMTP_SENHA,
                      NOTIF_EMAIL_PARA (lista separada por virgula). Anexa o resumo .md do dia, se existir.
  (b) WhatsApp Z-API: NOTIF_ZAPI_INSTANCIA, NOTIF_ZAPI_TOKEN, NOTIF_ZAPI_CLIENT_TOKEN (opcional, header Client-Token),
                      NOTIF_WHATS_PARA (lista de numeros DA EQUIPE, separada por virgula).
  (c) webhook JSON  : NOTIF_WEBHOOK_URL. POST {"texto": ..., "assunto": ...}

Nada aqui levanta excecao para o robo: cada canal devolve um status
("<canal>: enviado ...", "<canal>: pulado ...", "<canal>: erro ...").
Os destinatarios vem SOMENTE do .env. Nao existe parametro de destino na chamada.
"""
from __future__ import annotations

import json
import logging
import os
import re
import smtplib
import urllib.request
from datetime import date, datetime
from email.message import EmailMessage
from pathlib import Path

from . import config
from .modelos import Requerimento
from .resumo import ROTULOS

log = logging.getLogger("gerid.notificar")

ZAPI_BASE = "https://api.z-api.io/instances/{inst}/token/{tok}/send-text"
ARQ_MARCA = "notificacoes.json"  # dentro de .dados/ (fora do git)
_CPF_FMT = re.compile(r"\b\d{3}\.\d{3}\.\d{3}-\d{2}\b")


# ---------- utilitarios ----------

def _env(nome: str) -> str:
    return os.getenv(nome, "").strip()


def _lista(valor: str) -> list[str]:
    return [p.strip() for p in valor.split(",") if p.strip()]


def _sem_cpf(texto: str) -> str:
    """Mascara CPF formatado. Numero de protocolo nao e mascarado."""
    return _CPF_FMT.sub("<cpf>", texto or "")


def _nome_curto(nome: str) -> str:
    """'MARIA APARECIDA SILVA SANTOS' -> 'Maria S.'"""
    partes = (nome or "").split()
    if not partes:
        return "-"
    primeiro = partes[0].capitalize()
    if len(partes) == 1:
        return primeiro
    return f"{primeiro} {partes[-1][0].upper()}."


def _prazo_txt(dias: int) -> str:
    if dias < 0:
        return f"VENCIDA ha {-dias} dia(s)"
    if dias == 0:
        return "vence HOJE"
    return f"faltam {dias} dia(s)"


def _erro(e: Exception, *segredos: str) -> str:
    """Mensagem curta do erro, sem segredos (token, senha)."""
    msg = str(e)[:160]
    for s in segredos:
        if s:
            msg = msg.replace(s, "***")
    return f"erro {type(e).__name__}: {msg}"


# ---------- textos ----------

def montar_aviso_curto(reqs: list[Requerimento], mudancas: dict | None = None,
                       hoje: date | None = None) -> str:
    """Texto curto para WhatsApp/e-mail: totais, exigencias vencendo, mudancas. Sem CPF, nomes encurtados."""
    hoje = hoje or date.today()
    mudancas = mudancas or {}
    alerta = config.ALERTA_DIAS

    contagem: dict[str, int] = {}
    for r in reqs:
        contagem[r.categoria] = contagem.get(r.categoria, 0) + 1
    partes = ", ".join(f"{ROTULOS.get(k, k)} {v}" for k, v in sorted(contagem.items(), key=lambda x: -x[1]))

    linhas = [f"GERID INSS - {hoje:%d/%m/%Y}",
              f"{len(reqs)} requerimento(s): {partes or '-'}",
              f"Exigencias em aberto: {contagem.get('exigencia', 0)}"]

    urgentes = []
    for r in reqs:
        if r.categoria != "exigencia":
            continue
        d = r.dias_restantes(hoje)
        if d is not None and d <= alerta:
            urgentes.append((d, r))
    if urgentes:
        urgentes.sort(key=lambda x: x[0])
        linhas.append(f"URGENTE - exigencia vencendo em ate {alerta} dia(s):")
        for d, r in urgentes:
            est = " (estimado)" if r.prazo_estimado else ""
            linhas.append(f"- {r.protocolo} {_nome_curto(r.requerente)} - prazo {r.prazo_calculado}{est} - {_prazo_txt(d)}")

    mudaram = mudancas.get("mudaram") or []
    if mudaram:
        linhas.append(f"Mudaram de status ({len(mudaram)}):")
        for r, antes in mudaram[:10]:
            linhas.append(f"- {r.protocolo} {_nome_curto(r.requerente)}: {antes or '-'} -> {r.status or '-'}")
        if len(mudaram) > 10:
            linhas.append(f"... e mais {len(mudaram) - 10}")

    novos = mudancas.get("novos") or []
    if novos:
        linhas.append(f"Novos ({len(novos)}):")
        for r in novos[:10]:
            linhas.append(f"- {r.protocolo} {_nome_curto(r.requerente)}: {r.servico or '-'} ({r.status or '-'})")
        if len(novos) > 10:
            linhas.append(f"... e mais {len(novos) - 10}")

    sumiram = mudancas.get("sumiram") or []
    if sumiram:
        linhas.append(f"Nao apareceram nesta leitura ({len(sumiram)}): {', '.join(sumiram[:10])}")

    if mudancas.get("primeira_vez"):
        linhas.append("Primeira leitura: a partir da proxima aparecem as mudancas.")

    linhas.append("Detalhes no resumo do PC (saida/). Cumprir exigencia e a advogada quem faz.")
    return _sem_cpf("\n".join(linhas))


def aviso_falha(motivo: str = "", agora: datetime | None = None) -> str:
    agora = agora or datetime.now()
    motivo = _sem_cpf(" ".join((motivo or "sem detalhe").split()))[:300]
    return (f"GERID: robo nao conseguiu entrar hoje ({agora:%d/%m/%Y %H:%M}): token espetado? PC ligado?\n"
            f"Motivo: {motivo}\n"
            "Se a sessao caiu, rode 'python -m gerid login' no PC do escritorio com o token espetado.")


# ---------- canais ----------

def _post_json(url: str, corpo: dict, cabecalhos: dict, timeout: int = 30) -> int:
    dados = json.dumps(corpo, ensure_ascii=False).encode("utf-8")
    req = urllib.request.Request(url, data=dados, headers=cabecalhos, method="POST")
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        return resp.status


def _resumo_do_dia(hoje: date) -> Path | None:
    p = config.PASTA_SAIDA / f"resumo_{hoje.isoformat()}.md"
    return p if p.exists() else None


def _email(texto: str, assunto: str, anexo: Path | None) -> str:
    host = _env("NOTIF_SMTP_HOST")
    para = _lista(_env("NOTIF_EMAIL_PARA"))
    if not host or not para:
        return "email: pulado (NOTIF_SMTP_HOST ou NOTIF_EMAIL_PARA nao configurado)"
    usuario = _env("NOTIF_SMTP_USER")
    senha = _env("NOTIF_SMTP_SENHA")
    try:
        porta = int(_env("NOTIF_SMTP_PORT") or 587)
        msg = EmailMessage()
        msg["Subject"] = assunto
        msg["From"] = usuario or para[0]
        msg["To"] = ", ".join(para)
        msg.set_content(texto)
        if anexo and anexo.exists():
            msg.add_attachment(anexo.read_bytes(), maintype="text", subtype="markdown", filename=anexo.name)
        conexao = smtplib.SMTP_SSL(host, porta, timeout=30) if porta == 465 else smtplib.SMTP(host, porta, timeout=30)
        with conexao as s:
            if porta != 465:
                s.starttls()
            if usuario and senha:
                s.login(usuario, senha)
            s.send_message(msg)
        return f"email: enviado para {len(para)} destinatario(s)"
    except Exception as e:
        return "email: " + _erro(e, senha)


def _whatsapp(texto: str) -> str:
    inst = _env("NOTIF_ZAPI_INSTANCIA")
    tok = _env("NOTIF_ZAPI_TOKEN")
    para = _lista(_env("NOTIF_WHATS_PARA"))
    if not (inst and tok and para):
        return "whatsapp: pulado (NOTIF_ZAPI_INSTANCIA, NOTIF_ZAPI_TOKEN ou NOTIF_WHATS_PARA nao configurado)"
    client = _env("NOTIF_ZAPI_CLIENT_TOKEN")
    cabecalhos = {"Content-Type": "application/json"}
    if client:
        cabecalhos["Client-Token"] = client
    url = ZAPI_BASE.format(inst=inst, tok=tok)
    ok, falhas = 0, []
    for numero in para:
        try:
            _post_json(url, {"phone": numero, "message": texto}, cabecalhos)
            ok += 1
        except Exception as e:
            falhas.append(_erro(e, tok, client, inst))
    if ok == 0:
        return f"whatsapp: erro em {len(falhas)} de {len(para)} ({falhas[0]})"
    extra = f"; falhou em {len(falhas)}" if falhas else ""
    return f"whatsapp: enviado ({ok}/{len(para)}){extra}"


def _webhook(texto: str, assunto: str) -> str:
    url = _env("NOTIF_WEBHOOK_URL")
    if not url:
        return "webhook: pulado (NOTIF_WEBHOOK_URL nao configurado)"
    try:
        status = _post_json(url, {"texto": texto, "assunto": assunto}, {"Content-Type": "application/json"})
        return f"webhook: enviado (HTTP {status})"
    except Exception as e:
        return "webhook: " + _erro(e)


def enviar(texto: str, assunto: str, anexar_resumo: bool = True, hoje: date | None = None) -> list[str]:
    """Envia pelos canais configurados. Devolve um status por canal. Nunca levanta excecao."""
    hoje = hoje or date.today()
    texto = _sem_cpf(texto)
    assunto = _sem_cpf(assunto)
    anexo = _resumo_do_dia(hoje) if anexar_resumo else None
    canais = (
        ("email", lambda: _email(texto, assunto, anexo)),
        ("whatsapp", lambda: _whatsapp(texto)),
        ("webhook", lambda: _webhook(texto, assunto)),
    )
    status: list[str] = []
    for nome, fn in canais:
        try:
            status.append(fn())
        except Exception as e:  # rede de seguranca: o robo nunca cai por causa de aviso
            status.append(f"{nome}: erro inesperado {type(e).__name__}")
    for s in status:
        log.info("aviso: %s", s)
    return status


# ---------- aviso de falha: no maximo 1 por dia ----------

def _ler_marca() -> dict:
    try:
        return json.loads((config.PASTA_DADOS / ARQ_MARCA).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}


def _gravar_marca(marca: dict) -> None:
    try:
        config.PASTA_DADOS.mkdir(parents=True, exist_ok=True)
        (config.PASTA_DADOS / ARQ_MARCA).write_text(json.dumps(marca), encoding="utf-8")
    except OSError as e:
        log.warning("nao consegui gravar a marca de aviso: %s", e)


def enviar_falha(motivo: str = "", hoje: date | None = None, agora: datetime | None = None) -> list[str]:
    """Aviso de falha da rotina. Manda no maximo 1 por dia; a marca fica em .dados/notificacoes.json.
    Se nenhum canal confirmar envio, a marca nao e gravada e a proxima falha do dia tenta de novo."""
    hoje = hoje or date.today()
    marca = _ler_marca()
    if marca.get("falha_avisada_em") == hoje.isoformat():
        return ["falha: aviso de hoje ja enviado (1 por dia)"]
    status = enviar(aviso_falha(motivo, agora), f"GERID: robo nao conseguiu entrar ({hoje:%d/%m/%Y})",
                    anexar_resumo=False, hoje=hoje)
    if any(s.split(": ", 1)[-1].startswith("enviado") for s in status):
        marca["falha_avisada_em"] = hoje.isoformat()
        _gravar_marca(marca)
    return status
