"""Agenda de prazos do GERID: gera saida/prazos_gerid.ics (RFC 5545) e, opcionalmente, faz upsert no Google Calendar.

Regras:
- Entra na agenda todo requerimento com categoria "exigencia" e prazo_calculado (DD/MM/AAAA).
- Evento de dia inteiro no dia do prazo, com alarmes 3 dias e 1 dia antes (VALARM).
- UID estavel = protocolo + tipo: reimportar o .ics ou rodar o upsert atualiza o evento, nao duplica.
- Titulo "INSS exigencia - PROTOCOLO - Primeiro nome"; prazo estimado recebe "(estimado)".
- Descricao nunca tem CPF nem o nome completo do requerente.
- Feriados NAO alteram o prazo: a data vem da tela ou da ultima movimentacao + PRAZO_EXIGENCIA_DIAS.
- Extras: lista [{"id", "titulo", "data", "descricao"}] para recursos/pericias gerados por outros modulos.
- Google Calendar (opcional): GOOGLE_CALENDAR_ID + GOOGLE_TOKEN_JSON (caminho do token OAuth) e
  google-api-python-client instalado. Sem isso, so o ICS e gravado.
"""
from __future__ import annotations

import logging
import os
import re
from datetime import datetime, timedelta, timezone
from pathlib import Path

from gerid import config
from gerid.modelos import Requerimento, ler_data

log = logging.getLogger("gerid.agenda")

ARQ_ICS = config.PASTA_SAIDA / "prazos_gerid.ics"
PRODID = "-//Alves Carneiro Advocacia//GERID INSS//PT-BR"
DOMINIO_UID = "gerid-inss.local"
ESCOPO_GOOGLE = "https://www.googleapis.com/auth/calendar.events"
# (dias antes do prazo, texto do alarme)
ALARMES = ((3, "em 3 dias"), (1, "amanha"))

_CPF = re.compile(r"\b\d{3}\.?\d{3}\.?\d{3}-?\d{2}\b")


def _limpa(texto) -> str:
    """Tira espacos da borda e qualquer CPF que aparecer em texto livre."""
    return _CPF.sub("[CPF omitido]", str(texto or "")).strip()


def _uid(identificador: str, tipo: str) -> str:
    base = re.sub(r"[^A-Za-z0-9]+", "-", str(identificador)).strip("-") or "sem-id"
    return f"{base}-{tipo}@{DOMINIO_UID}"


def _primeiro_nome(nome: str) -> str:
    partes = str(nome or "").split()
    return partes[0].title() if partes else ""


def _de_requerimento(r: Requerimento) -> dict:
    dia = ler_data(r.prazo_calculado)
    if dia is None:
        raise ValueError(f"prazo invalido: {r.prazo_calculado!r}")
    estimado = bool(r.prazo_estimado)
    titulo = f"INSS exigência – {r.protocolo} – {_primeiro_nome(r.requerente)}".rstrip(" –")
    if estimado:
        titulo += " (estimado)"
    origem = ("estimado: contado a partir da ultima movimentacao; confirmar no GERID" if estimado
              else "informado pela tela do GERID")
    linhas = [
        f"Protocolo: {r.protocolo}",
        f"Servico: {_limpa(r.servico) or '-'}",
        f"Status: {_limpa(r.status) or '-'}",
        f"Prazo: {r.prazo_calculado} ({origem})",
        f"Unidade: {_limpa(r.unidade) or '-'}",
    ]
    return {"uid": _uid(r.protocolo, "exigencia"), "dia": dia, "titulo": titulo,
            "descricao": "\n".join(linhas)}


def _de_extra(x: dict) -> dict:
    id_ = str(x.get("id") or "").strip()
    if not id_:
        raise ValueError("extra sem id")
    dia = ler_data(x.get("data"))
    if dia is None:
        raise ValueError(f"extra {id_}: data invalida {x.get('data')!r}")
    return {"uid": _uid(id_, "extra"), "dia": dia,
            "titulo": _limpa(x.get("titulo")) or "Prazo",
            "descricao": _limpa(x.get("descricao"))}


def _coletar(reqs, extras) -> tuple[list[dict], int]:
    eventos: list[dict] = []
    ignorados = 0
    for r in reqs or []:
        if getattr(r, "categoria", "") != "exigencia" or not r.prazo_calculado:
            ignorados += 1
            continue
        try:
            eventos.append(_de_requerimento(r))
        except ValueError as e:
            log.warning("agenda: requerimento ignorado (%s)", e)
            ignorados += 1
    for x in extras or []:
        try:
            eventos.append(_de_extra(x))
        except (ValueError, AttributeError, TypeError) as e:
            log.warning("agenda: extra ignorado (%s)", e)
            ignorados += 1
    unicos: dict[str, dict] = {}
    for ev in eventos:
        if ev["uid"] in unicos:
            log.warning("agenda: UID duplicado ignorado: %s", ev["uid"])
            continue
        unicos[ev["uid"]] = ev
    return sorted(unicos.values(), key=lambda e: (e["dia"], e["uid"])), ignorados


def _escapar(texto) -> str:
    """Escape de TEXT do RFC 5545: barra invertida, virgula, ponto e virgula e quebra de linha."""
    s = str(texto)
    return (s.replace("\\", "\\\\").replace(";", "\\;").replace(",", "\\,")
             .replace("\r\n", "\\n").replace("\n", "\\n").replace("\r", ""))


def _dobrar(linha: str) -> str:
    """Quebra linha com mais de 75 octetos (RFC 5545 3.1). Nunca corta um caractere UTF-8 ao meio."""
    partes: list[str] = []
    atual = b""
    limite = 75
    for ch in linha:
        b = ch.encode("utf-8")
        if len(atual) + len(b) > limite:
            partes.append(atual.decode("utf-8"))
            atual = b
            limite = 74  # a linha continuada comeca com espaco, que conta como 1 octeto
        else:
            atual += b
    partes.append(atual.decode("utf-8"))
    return "\r\n ".join(partes)


def _vevent(ev: dict, dtstamp: str) -> list[str]:
    fim = ev["dia"] + timedelta(days=1)  # DTEND de dia inteiro e exclusivo
    linhas = [
        "BEGIN:VEVENT",
        f"UID:{ev['uid']}",
        f"DTSTAMP:{dtstamp}",
        f"DTSTART;VALUE=DATE:{ev['dia']:%Y%m%d}",
        f"DTEND;VALUE=DATE:{fim:%Y%m%d}",
        f"SUMMARY:{_escapar(ev['titulo'])}",
        f"DESCRIPTION:{_escapar(ev['descricao'])}",
        "TRANSP:TRANSPARENT",
        "CLASS:PRIVATE",
    ]
    for dias, quando in ALARMES:
        linhas += [
            "BEGIN:VALARM",
            "ACTION:DISPLAY",
            f"DESCRIPTION:{_escapar(ev['titulo'] + ' - prazo ' + quando)}",
            f"TRIGGER:-P{dias}D",
            "END:VALARM",
        ]
    linhas.append("END:VEVENT")
    return linhas


def _corpo_google(ev: dict) -> dict:
    fim = ev["dia"] + timedelta(days=1)
    return {
        "iCalUID": ev["uid"],
        "summary": ev["titulo"],
        "description": ev["descricao"],
        "start": {"date": ev["dia"].isoformat()},
        "end": {"date": fim.isoformat()},
        "transparency": "transparent",
        "visibility": "private",
        "reminders": {"useDefault": False,
                      "overrides": [{"method": "popup", "minutes": dias * 1440} for dias, _ in ALARMES]},
    }


def _servico_google(caminho_token: str):
    """Monta o cliente da Calendar API a partir do token OAuth (so importa as libs quando usado)."""
    from google.auth.transport.requests import Request
    from google.oauth2.credentials import Credentials
    from googleapiclient.discovery import build

    creds = Credentials.from_authorized_user_file(caminho_token, [ESCOPO_GOOGLE])
    if not creds.valid and creds.refresh_token:
        creds.refresh(Request())
    return build("calendar", "v3", credentials=creds, cache_discovery=False)


def _sincronizar_google(eventos: list[dict]) -> int:
    """Upsert por iCalUID. Devolve quantos eventos foram gravados (0 se nao configurado ou falhou)."""
    calendario = os.getenv("GOOGLE_CALENDAR_ID", "").strip()
    token = os.getenv("GOOGLE_TOKEN_JSON", "").strip()
    if not calendario or not token:
        return 0
    if not Path(token).is_file():
        log.warning("agenda: GOOGLE_TOKEN_JSON nao encontrado; so ICS")
        return 0
    try:
        import googleapiclient  # noqa: F401
    except ImportError:
        log.warning("agenda: google-api-python-client nao instalado; so ICS")
        return 0
    try:
        servico = _servico_google(token)
        feitos = 0
        for ev in eventos:
            corpo = _corpo_google(ev)
            existentes = (servico.events().list(calendarId=calendario, iCalUID=ev["uid"],
                                                showDeleted=False).execute().get("items", []))
            if existentes:
                servico.events().update(calendarId=calendario, eventId=existentes[0]["id"],
                                        body=corpo).execute()
            else:
                servico.events().insert(calendarId=calendario, body=corpo).execute()
            feitos += 1
        return feitos
    except Exception as e:  # credencial/rede nao podem derrubar o ICS
        log.error("agenda: falha no Google Calendar (%s: %s)", type(e).__name__, e)
        return 0


def gerar(reqs, extras=None) -> Path:
    """Grava o .ics com os prazos de exigencia (+ extras) e, se configurado, faz upsert no Google Calendar."""
    eventos, ignorados = _coletar(reqs, extras)
    dtstamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    linhas = [
        "BEGIN:VCALENDAR",
        "VERSION:2.0",
        f"PRODID:{PRODID}",
        "CALSCALE:GREGORIAN",
        "METHOD:PUBLISH",
        "X-WR-CALNAME:Prazos GERID INSS",
    ]
    for ev in eventos:
        linhas += _vevent(ev, dtstamp)
    linhas.append("END:VCALENDAR")
    texto = "\r\n".join(_dobrar(linha) for linha in linhas) + "\r\n"

    ARQ_ICS.parent.mkdir(parents=True, exist_ok=True)
    ARQ_ICS.write_bytes(texto.encode("utf-8"))
    log.info("agenda: %d evento(s) em %s (ignorados: %d)", len(eventos), ARQ_ICS, ignorados)

    if eventos:
        feitos = _sincronizar_google(eventos)
        if feitos:
            log.info("agenda: %d evento(s) sincronizados no Google Calendar", feitos)
    return ARQ_ICS
