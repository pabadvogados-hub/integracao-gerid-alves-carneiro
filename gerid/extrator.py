"""Le os requerimentos do GERID por duas estrategias (telas.json > estrategia):
- "tabela": le a tabela da tela (HTML ou grade Angular) e segue a paginacao
- "api":    chama a API interna que a propria tela usa (descoberta no modo mapear), com a sessao

Regra: leitura INCOMPLETA nunca pode parecer leitura completa (senao o estado marca requerimentos
como "sumiram"). Por isso falhas de paginacao levantam erro em vez de parar em silencio.
"""
from __future__ import annotations

import json
import logging
import time

from playwright.sync_api import Page

from . import config
from .modelos import Requerimento, mapear_colunas, normalizar
from .navegador import AcaoProibida, SessaoExpirada, _permitido, clicar_seguro, ir

log = logging.getLogger("gerid")

# Devolve todas as tabelas/grades da tela como {cabecalhos, linhas[[texto]], links[[href]]}.
# Tabela sem linhas e devolvida tambem (se tiver cabecalho): "tabela vazia" e resultado legitimo.
JS_TABELAS = """
(seletor) => {
  const alvos = seletor ? [...document.querySelectorAll(seletor)]
    : [...document.querySelectorAll('table, [role=grid], [role=table], mat-table')];
  return alvos.map(t => {
    let cab = [...t.querySelectorAll('thead th, [role=columnheader], mat-header-cell')].map(c => c.innerText.trim());
    let linhas = [...t.querySelectorAll('tbody tr, [role=row]:not(:has([role=columnheader])), mat-row')];
    if (!cab.length && linhas.length) {
      cab = [...linhas[0].querySelectorAll('th, td')].map(c => c.innerText.trim());
      linhas = linhas.slice(1);
    }
    return {
      cabecalhos: cab,
      linhas: linhas.map(r => [...r.querySelectorAll('td, [role=cell], [role=gridcell], mat-cell')].map(c => c.innerText.trim())),
      links: linhas.map(r => [...r.querySelectorAll('a[href]')].map(a => a.href)),
    };
  }).filter(t => t.cabecalhos.length || t.linhas.length);
}
"""


def escolher_tabela(tabelas: list[dict], sinonimos: dict) -> tuple[dict, dict[int, str]] | None:
    """A tabela certa e a que casa mais colunas conhecidas (e precisa ter protocolo)."""
    melhor = None
    for t in tabelas:
        mapa = mapear_colunas(t["cabecalhos"], sinonimos)
        if "protocolo" not in mapa.values():
            continue
        if melhor is None or len(mapa) > len(melhor[1]):
            melhor = (t, mapa)
    return melhor


def linhas_para_brutos(tabela: dict, mapa: dict[int, str]) -> list[dict]:
    """Uma linha -> {campo: valor}. Se duas colunas mapeiam para o mesmo campo, vale a primeira
    preenchida (a segunda nao apaga a primeira)."""
    brutos = []
    links = tabela.get("links", [])
    for i, linha in enumerate(tabela["linhas"]):
        bruto: dict = {campo: "" for campo in mapa.values()}
        for idx in sorted(mapa):
            if idx >= len(linha):
                continue
            campo, valor = mapa[idx], linha[idx]
            if not bruto[campo] and valor:
                bruto[campo] = valor
        if i < len(links) and links[i]:
            bruto["link_detalhe"] = links[i][0]
        brutos.append(bruto)
    return brutos


def _tabela_atual(pagina: Page, telas: dict):
    tabelas = pagina.evaluate(JS_TABELAS, telas["lista"].get("seletor_tabela") or None)
    return escolher_tabela(tabelas, telas["colunas"])


def ler_por_tabela(pagina: Page, telas: dict) -> list[dict]:
    cfg = telas["lista"]
    url = cfg.get("url") or config.GERID_URL
    ir(pagina, url, cfg.get("aguardar_seletor") or None)
    espera = int(cfg.get("espera_ms", 1500))
    todos: list[dict] = []
    vistos: set[str] = set()
    for n in range(int(cfg.get("max_paginas", 50))):
        escolha = _tabela_atual(pagina, telas)
        if not escolha:
            if n == 0:
                raise RuntimeError("Nenhuma tabela com coluna de protocolo na tela. "
                                   "Rode 'python -m gerid mapear' e ajuste telas.local.json")
            raise RuntimeError(f"Paginacao: a tabela sumiu na pagina {n + 1} (leitura incompleta, nada gravado)")
        linhas = linhas_para_brutos(*escolha)
        novos = []
        for b in linhas:
            proto = b.get("protocolo")
            if proto and proto not in vistos:
                vistos.add(proto)
                novos.append(b)
        if not linhas:
            break  # tabela vazia nesta pagina: fim
        if not novos:
            log.warning("Paginacao: pagina %d so repetiu requerimentos ja lidos; encerrando", n + 1)
            break
        todos += novos
        primeiro = linhas[0].get("protocolo", "")
        if not _proxima_pagina(pagina, telas):
            break
        estado_troca = _esperar_troca(pagina, telas, primeiro, espera)
        if estado_troca == "sumiu":
            raise RuntimeError(f"Paginacao: a tabela sumiu depois de 'proxima' (pagina {n + 2}); "
                               f"leitura incompleta, nada gravado")
        if estado_troca == "mesma":
            log.warning("Paginacao: 'proxima' nao trocou a pagina (%d lidos ate aqui); conferir contagem", len(todos))
            break
    log.info("Tabela: %d requerimento(s) lidos", len(todos))
    return todos


def _esperar_troca(pagina: Page, telas: dict, protocolo_anterior: str, espera_ms: int) -> str:
    """Espera a grade carregar depois do clique. Devolve 'trocou', 'mesma' ou 'sumiu'.
    Durante a navegacao o evaluate pode falhar: conta como 'ainda carregando'."""
    fim = time.time() + max(espera_ms * 4, 6000) / 1000
    ultimo = "sumiu"
    while time.time() < fim:
        pagina.wait_for_timeout(max(espera_ms // 3, 300))
        try:
            escolha = _tabela_atual(pagina, telas)
        except Exception:
            ultimo = "sumiu"
            continue
        if not escolha:
            ultimo = "sumiu"
            continue
        linhas = linhas_para_brutos(*escolha)
        if linhas and linhas[0].get("protocolo") != protocolo_anterior:
            return "trocou"
        ultimo = "mesma"
    return ultimo


def _proxima_pagina(pagina: Page, telas: dict) -> bool:
    for seletor in telas["lista"].get("proxima_pagina", []):
        botao = pagina.locator(seletor).first
        try:
            if botao.count() and botao.is_visible() and botao.is_enabled():
                clicar_seguro(botao, telas)
                return True
        except AcaoProibida:
            raise
        except Exception:
            continue
    return False


def _caminho(obj, caminho: str):
    for parte in [p for p in caminho.split(".") if p]:
        try:
            if isinstance(obj, list):
                obj = obj[int(parte)]
            else:
                obj = (obj or {}).get(parte)
        except (IndexError, ValueError, TypeError, AttributeError):
            return None
    return obj


def _cabecalho_token(pagina: Page, cfg: dict) -> dict:
    """Apps Angular guardam o token no sessionStorage/localStorage; a API exige no cabecalho."""
    if not cfg.get("chave"):
        return {}
    armazenamento = "sessionStorage" if cfg.get("onde", "sessionStorage") == "sessionStorage" else "localStorage"
    valor = pagina.evaluate(f"(k) => window.{armazenamento}.getItem(k)", cfg["chave"])
    if not valor:
        return {}
    if cfg.get("campo_json"):
        try:
            valor = _caminho(json.loads(valor), cfg["campo_json"])
        except Exception:
            pass
    if not valor:
        return {}
    return {cfg.get("header", "Authorization"): f"{cfg.get('prefixo', 'Bearer ')}{valor}"}


def ler_por_api(pagina: Page, telas: dict) -> list[dict]:
    """Usa a mesma API que a tela chama. pagina.request NAO passa pela rota do contexto, entao a
    trava (_permitido) e aplicada aqui, antes de cada chamada."""
    cfg = telas["api"]
    if not cfg.get("url"):
        raise SystemExit("telas.json > api.url vazio. Rode o modo mapear e preencha telas.local.json")
    metodo = cfg.get("metodo", "GET").upper()
    permitidos = telas.get("seguranca", {}).get("posts_de_consulta", [])
    if metodo not in ("GET", "POST"):
        raise AcaoProibida(f"{metodo} nao e permitido na leitura da API")
    if metodo == "POST" and not _permitido("POST", cfg["url"], permitidos):
        raise AcaoProibida(f"POST em {cfg['url']} nao esta em seguranca.posts_de_consulta")
    ir(pagina, telas["lista"].get("url") or config.GERID_URL)  # garante cookies/token do app
    campos_api = telas.get("campos_api", {})  # campo_nosso -> caminho no item JSON
    headers = _cabecalho_token(pagina, cfg.get("token") or {})
    tamanho = int(cfg.get("tamanho", 50))
    todos: list[dict] = []
    vistos: set[str] = set()
    for n in range(int(cfg.get("max_paginas", 50))):
        params: dict = {}
        if cfg.get("pagina_param"):
            params[cfg["pagina_param"]] = n
        if cfg.get("tamanho_param"):
            params[cfg["tamanho_param"]] = tamanho
        if metodo == "GET":
            resp = pagina.request.get(cfg["url"], params=params, headers=headers)
        else:
            corpo = dict(cfg.get("corpo") or {}, **params)
            resp = pagina.request.fetch(cfg["url"], method="POST", data=corpo, headers=headers)
        if resp.status in (401, 403):
            raise SessaoExpirada("API respondeu %s: sessao expirada. Rode: python -m gerid login" % resp.status)
        if resp.status >= 400:
            raise RuntimeError(f"API respondeu HTTP {resp.status} (pagina {n})")
        try:
            dados = resp.json()
        except Exception as e:
            raise SessaoExpirada("API nao devolveu JSON (a sessao provavelmente caiu e a tela voltou ao login). "
                                 "Rode: python -m gerid login") from e
        itens = _caminho(dados, cfg.get("caminho_lista", "")) or []
        if not isinstance(itens, list):
            raise RuntimeError("telas.json > api.caminho_lista nao aponta para uma lista")
        if not itens:
            break
        novos = 0
        for item in itens:
            reg = {k: _caminho(item, c) for k, c in campos_api.items()} if campos_api else item
            if isinstance(reg, dict) and reg.get("protocolo"):
                chave = str(reg["protocolo"])
            else:
                chave = json.dumps(reg, sort_keys=True, default=str)
            if chave in vistos:
                continue
            vistos.add(chave)
            todos.append(reg)
            novos += 1
        if not cfg.get("pagina_param") or len(itens) < tamanho or novos == 0:
            break  # sem paginacao, ultima pagina, ou API repetiu tudo (evita loop)
    log.info("API: %d requerimento(s) lidos", len(todos))
    return todos


def ler_requerimentos(pagina: Page, telas: dict) -> list[Requerimento]:
    brutos = ler_por_api(pagina, telas) if telas.get("estrategia") == "api" else ler_por_tabela(pagina, telas)
    reqs = [normalizar(b, telas, config.PRAZO_EXIGENCIA_DIAS) for b in brutos]
    return [r for r in reqs if r]
