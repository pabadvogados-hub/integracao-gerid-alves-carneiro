"""Configuracoes centralizadas (lidas do .env e do telas.json)."""
from __future__ import annotations

import json
import os
from pathlib import Path

from dotenv import load_dotenv

RAIZ = Path(__file__).resolve().parent.parent
load_dotenv(RAIZ / ".env")

PASTA_SESSAO = RAIZ / ".sessao"
ARQ_SESSAO = PASTA_SESSAO / "storage_state.json"
PASTA_DADOS = RAIZ / ".dados"
ARQ_BANCO = PASTA_DADOS / "gerid.db"
PASTA_SAIDA = RAIZ / "saida"
ARQ_TELAS = Path(__file__).resolve().parent / "telas.json"
ARQ_TELAS_LOCAL = RAIZ / "telas.local.json"  # sobrescreve o padrao; fica fora do git

GERID_URL = os.getenv("GERID_URL", "").strip()
PASTA_CLIENTES = os.getenv("PASTA_CLIENTES", "").strip()
MOSTRAR_NAVEGADOR = os.getenv("MOSTRAR_NAVEGADOR", "true").lower() in ("1", "true", "sim", "yes")
PRAZO_EXIGENCIA_DIAS = int(os.getenv("PRAZO_EXIGENCIA_DIAS", "30"))
ALERTA_DIAS = int(os.getenv("ALERTA_DIAS", "5"))
# "certificado" = gov.br com certificado A3 (login sozinho todo dia) | "govbr" = senha + 2 fatores (manual)
LOGIN_MODO = os.getenv("LOGIN_MODO", "certificado").strip().lower()
# Chrome instalado (usa o repositorio de certificados do Windows, onde o A3 aparece)
NAVEGADOR_CANAL = os.getenv("NAVEGADOR_CANAL", "chrome").strip() or None

# Hosts de login (gov.br). Se a pagina cair aqui, a sessao expirou.
HOSTS_LOGIN = ("sso.acesso.gov.br", "acesso.gov.br", "sso.staging.acesso.gov.br")


def carregar_telas() -> dict:
    """telas.json (padrao, versionado) + telas.local.json (ajustes do escritorio, fora do git)."""
    base = json.loads(ARQ_TELAS.read_text(encoding="utf-8"))
    if ARQ_TELAS_LOCAL.exists():
        local = json.loads(ARQ_TELAS_LOCAL.read_text(encoding="utf-8"))
        _mesclar(base, local)
    return base


def _mesclar(base: dict, extra: dict) -> None:
    for k, v in extra.items():
        if isinstance(v, dict) and isinstance(base.get(k), dict):
            _mesclar(base[k], v)
        else:
            base[k] = v


def garantir_pastas() -> None:
    for p in (PASTA_SESSAO, PASTA_DADOS, PASTA_SAIDA):
        p.mkdir(exist_ok=True)
