"""Envia a leitura do dia para o SISTEMA do escritorio (todo dia, automatico).

Destino configurado no .env:
  SISTEMA_URL=https://.../api/gerid/sincronizar   (endpoint que recebe o lote)
  SISTEMA_TOKEN=...                               (Bearer)
Se SISTEMA_URL estiver vazio, grava o lote em saida/lote_AAAA-MM-DD.json (para conferir/importar).

Contrato do lote (o sistema faz UPSERT por 'protocolo'):
{
  "origem": "gerid", "lido_em": "2026-12-11T07:00:00",
  "completo": true,                       # true = lista inteira (o que nao veio pode ter saido do GERID)
  "requerimentos": [ {protocolo, requerente, cpf, servico, status, categoria, data_entrada,
                      ultima_atualizacao, prazo, prazo_estimado, unidade, documentos: [nomes]} ],
  "mudancas": [ {protocolo, de, para} ], "novos": [protocolos], "sumiram": [protocolos]
}
"""
from __future__ import annotations

import json
import logging
import os
import urllib.request
from datetime import date, datetime

from . import config
from .modelos import Requerimento

log = logging.getLogger("gerid")


def montar_lote(reqs: list[Requerimento], mudancas: dict, docs: dict[str, list[str]] | None = None) -> dict:
    docs = docs or {}
    itens = []
    for r in reqs:
        d = r.to_dict()
        d.pop("extras", None)
        d["prazo"] = r.prazo_calculado or r.prazo
        d.pop("prazo_calculado", None)
        d["documentos"] = docs.get(r.protocolo, [])
        itens.append(d)
    return {
        "origem": "gerid",
        "lido_em": datetime.now().isoformat(timespec="seconds"),
        "completo": True,
        "requerimentos": itens,
        "mudancas": [{"protocolo": r.protocolo, "de": antes, "para": r.status} for r, antes in mudancas.get("mudaram", [])],
        "novos": [r.protocolo for r in mudancas.get("novos", [])],
        "sumiram": mudancas.get("sumiram", []),
    }


def enviar(lote: dict, tentativas: int = 3) -> str:
    url = os.getenv("SISTEMA_URL", "").strip()
    if not url:
        arq = config.PASTA_SAIDA / f"lote_{date.today().isoformat()}.json"
        arq.write_text(json.dumps(lote, ensure_ascii=False, indent=2), encoding="utf-8")
        return f"SISTEMA_URL vazio: lote gravado em {arq}"
    corpo = json.dumps(lote, ensure_ascii=False).encode("utf-8")
    cab = {"Content-Type": "application/json", "User-Agent": "gerid-sync/1.0"}
    if os.getenv("SISTEMA_TOKEN"):
        cab["Authorization"] = f"Bearer {os.getenv('SISTEMA_TOKEN')}"
    erro = None
    for n in range(tentativas):
        try:
            req = urllib.request.Request(url, data=corpo, headers=cab, method="POST")
            with urllib.request.urlopen(req, timeout=60) as resp:
                return f"Sistema recebeu {len(lote['requerimentos'])} requerimento(s) (HTTP {resp.status})"
        except Exception as e:  # rede/servidor: tenta de novo
            erro = e
            log.warning("Envio ao sistema falhou (%d/%d): %s", n + 1, tentativas, e)
    # nao perde o dia: guarda o lote para reenviar
    arq = config.PASTA_SAIDA / f"lote_PENDENTE_{date.today().isoformat()}.json"
    arq.write_text(json.dumps(lote, ensure_ascii=False, indent=2), encoding="utf-8")
    raise RuntimeError(f"Sistema nao recebeu ({erro}). Lote guardado em {arq}; reenviar com: python -m gerid reenviar")


def reenviar_pendentes() -> list[str]:
    msgs = []
    for arq in sorted(config.PASTA_SAIDA.glob("lote_PENDENTE_*.json")):
        msgs.append(enviar(json.loads(arq.read_text(encoding="utf-8"))))
        arq.unlink()
    return msgs or ["Nenhum lote pendente."]
