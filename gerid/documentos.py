"""Baixa comunicacoes/documentos de cada requerimento para a pasta do cliente.
So clica em links/botoes de DOWNLOAD (a trava recusa qualquer texto de envio/protocolo)."""
from __future__ import annotations

import hashlib
import logging
import re
from pathlib import Path
from urllib.parse import quote

from playwright.sync_api import Page

from . import config
from .modelos import Requerimento
from .navegador import AcaoProibida, clicar_seguro, ir

log = logging.getLogger("gerid")

_RESERVADOS = {"CON", "PRN", "AUX", "NUL", *(f"COM{i}" for i in range(1, 10)), *(f"LPT{i}" for i in range(1, 10))}


def _limpo(nome: str) -> str:
    """Nome de pasta seguro: sem separadores, sem '.'/'..' e sem espaco/ponto nas pontas."""
    s = re.sub(r'[<>:"/\\|?*\x00-\x1f]+', " ", str(nome or "")).strip().strip(" .")
    s = re.sub(r"\s+", " ", s).upper()
    if not s:
        return "SEM NOME"
    return "_" + s if s in _RESERVADOS else s


def _nome_arquivo(nome: str) -> str:
    """Pega so o nome (sem pasta vinda do servidor, ex. '../../x.pdf') e sanitiza."""
    base = Path(str(nome or "").replace("\\", "/")).name
    base = re.sub(r'[<>:"|?*\x00-\x1f]+', " ", base).strip().strip(" .")
    if not base:
        return "documento"
    stem = base.split(".", 1)[0].upper()
    return "_" + base if stem in _RESERVADOS else base


def pasta_do_cliente(r: Requerimento) -> Path:
    base = Path(config.PASTA_CLIENTES) if config.PASTA_CLIENTES else config.PASTA_SAIDA / "clientes"
    return base / _limpo(r.requerente or r.protocolo) / "INSS" / _limpo(r.protocolo)


def _mesmo_conteudo(a: Path, b: Path) -> bool:
    def digest(p: Path) -> str:
        h = hashlib.sha256()
        with open(p, "rb") as f:
            for bloco in iter(lambda: f.read(1 << 16), b""):
                h.update(bloco)
        return h.hexdigest()
    return a.stat().st_size == b.stat().st_size and digest(a) == digest(b)


def caminho_unico(pasta: Path, nome: str, conteudo: Path) -> Path | None:
    """Devolve onde salvar. None = mesmo arquivo ja existe (nao duplica).
    Nome igual com conteudo DIFERENTE ganha sufixo ' (2)', ' (3)'... (nao sobrescreve nem descarta)."""
    alvo = pasta / nome
    if not alvo.exists():
        return alvo
    if _mesmo_conteudo(alvo, conteudo):
        return None
    for i in range(2, 1000):
        cand = pasta / f"{alvo.stem} ({i}){alvo.suffix}"
        if not cand.exists():
            return cand
        if _mesmo_conteudo(cand, conteudo):
            return None
    raise RuntimeError(f"muitos arquivos com o nome {nome!r} em {pasta}")


def _ja_existente(pasta: Path, nome: str, conteudo: Path) -> Path | None:
    """Arquivo ja salvo em leitura anterior com o MESMO conteudo (nome ou sufixo ' (n)')."""
    alvo = pasta / nome
    candidatos = [alvo] + [pasta / f"{alvo.stem} ({i}){alvo.suffix}" for i in range(2, 1000)]
    for c in candidatos:
        if not c.exists():
            return None
        if _mesmo_conteudo(c, conteudo):
            return c
    return None


def baixar(pagina: Page, r: Requerimento, telas: dict) -> list[Path]:
    cfg = telas["documentos"]
    textos = [t for t in cfg.get("textos_download", []) if t and t.strip()]
    if not textos:
        log.warning("%s: documentos.textos_download vazio; nada baixado (por seguranca)", r.protocolo)
        return []
    modelo = cfg.get("url_detalhe") or ""
    url = modelo.replace("{protocolo}", quote(r.protocolo, safe="")) if modelo else (r.extras.get("link_detalhe") or "")
    if not url:
        log.info("%s: sem endereco de detalhe (configure documentos.url_detalhe)", r.protocolo)
        return []
    ir(pagina, url)
    destino = pasta_do_cliente(r)
    salvos: list[Path] = []
    padrao = "|".join(re.escape(t) for t in textos)
    alvos = pagina.locator("a, button").filter(has_text=re.compile(padrao, re.I))
    total = alvos.count()
    if total == 0:
        log.info("%s: nenhum link de download na tela de detalhe", r.protocolo)
    for i in range(min(total, int(cfg.get("max_por_requerimento", 15)))):
        alvo = alvos.nth(i)
        try:
            with pagina.expect_download(timeout=20000) as dl:
                clicar_seguro(alvo, telas)
            arquivo = dl.value
        except AcaoProibida as e:
            log.warning("%s: %s", r.protocolo, e)
            continue
        except Exception as e:
            log.warning("%s: item %d nao gerou download (%s)", r.protocolo, i, type(e).__name__)
            continue
        try:
            if arquivo.failure():
                log.warning("%s: item %d download falhou (%s)", r.protocolo, i, arquivo.failure())
                continue
            temporario = Path(arquivo.path())
            nome = _nome_arquivo(arquivo.suggested_filename)
            existente = _ja_existente(destino, nome, temporario)
            if existente is not None:
                # ja estava na pasta (leitura anterior): entra na lista mesmo assim, senao o lote
                # manda documentos=[] e o sistema pode apagar o que ja tinha
                if existente not in salvos:
                    salvos.append(existente)
                continue
            alvo_final = caminho_unico(destino, nome, temporario)
            destino.mkdir(parents=True, exist_ok=True)
            arquivo.save_as(alvo_final)
            salvos.append(alvo_final)
        except Exception as e:
            log.warning("%s: item %d nao foi salvo (%s)", r.protocolo, i, type(e).__name__)
    if salvos:
        log.info("%s: %d documento(s) em %s", r.protocolo, len(salvos), destino)
    return salvos  # novos + ja existentes: lista completa do requerimento
