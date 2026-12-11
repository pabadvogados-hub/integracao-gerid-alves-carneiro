"""Baixa comunicacoes/documentos de cada requerimento para a pasta do cliente.
So clica em links/botoes de DOWNLOAD (a trava recusa qualquer texto de envio/protocolo)."""
from __future__ import annotations

import logging
import re
from pathlib import Path

from playwright.sync_api import Page

from . import config
from .modelos import Requerimento
from .navegador import AcaoProibida, clicar_seguro, ir

log = logging.getLogger("gerid")


def _limpo(nome: str) -> str:
    return re.sub(r'[<>:"/\\|?*]+', " ", nome).strip().upper() or "SEM NOME"


def pasta_do_cliente(r: Requerimento) -> Path:
    base = Path(config.PASTA_CLIENTES) if config.PASTA_CLIENTES else config.PASTA_SAIDA / "clientes"
    return base / _limpo(r.requerente or r.protocolo) / "INSS" / r.protocolo


def baixar(pagina: Page, r: Requerimento, telas: dict) -> list[Path]:
    cfg = telas["documentos"]
    url = (cfg.get("url_detalhe") or "").replace("{protocolo}", r.protocolo) or r.extras.get("link_detalhe")
    if not url:
        log.info("%s: sem endereco de detalhe (configure documentos.url_detalhe)", r.protocolo)
        return []
    ir(pagina, url)
    destino = pasta_do_cliente(r)
    salvos: list[Path] = []
    padrao = "|".join(re.escape(t) for t in cfg.get("textos_download", []))
    alvos = pagina.locator("a, button").filter(has_text=re.compile(padrao, re.I))
    for i in range(min(alvos.count(), int(cfg.get("max_por_requerimento", 15)))):
        alvo = alvos.nth(i)
        try:
            with pagina.expect_download(timeout=20000) as dl:
                clicar_seguro(alvo, telas)
            arquivo = dl.value
            destino.mkdir(parents=True, exist_ok=True)
            caminho = destino / arquivo.suggested_filename
            if caminho.exists():
                continue  # ja baixado em leitura anterior
            arquivo.save_as(caminho)
            salvos.append(caminho)
        except AcaoProibida as e:
            log.warning("%s: %s", r.protocolo, e)
        except Exception as e:
            log.debug("%s: item %d sem download (%s)", r.protocolo, i, e)
    if salvos:
        log.info("%s: %d documento(s) em %s", r.protocolo, len(salvos), destino)
    return salvos
