"""Le os requerimentos do GERID por duas estrategias (telas.json > estrategia):
- "tabela": le a tabela da tela (HTML ou grade Angular) e segue a paginacao
- "api":    chama a API interna que a propria tela usa (descoberta no modo mapear), com a sessao
"""
from __future__ import annotations

import logging

from playwright.sync_api import Page

from . import config
from .modelos import Requerimento, mapear_colunas, normalizar
from .navegador import AcaoProibida, clicar_seguro, ir

log = logging.getLogger("gerid")

# Devolve todas as tabelas/grades da tela como {cabecalhos, linhas[[texto]], links[[href]]}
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
  }).filter(t => t.linhas.length);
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
    brutos = []
    for i, linha in enumerate(tabela["linhas"]):
        bruto = {campo: (linha[idx] if idx < len(linha) else "") for idx, campo in mapa.items()}
        links = tabela.get("links", [])
        if i < len(links) and links[i]:
            bruto["link_detalhe"] = links[i][0]
        brutos.append(bruto)
    return brutos


def ler_por_tabela(pagina: Page, telas: dict) -> list[dict]:
    cfg = telas["lista"]
    url = cfg.get("url") or config.GERID_URL
    ir(pagina, url, cfg.get("aguardar_seletor") or None)
    todos: list[dict] = []
    vistos: set[str] = set()
    for n in range(int(cfg.get("max_paginas", 50))):
        tabelas = pagina.evaluate(JS_TABELAS, cfg.get("seletor_tabela") or None)
        escolha = escolher_tabela(tabelas, telas["colunas"])
        if not escolha:
            if n == 0:
                log.error("Nenhuma tabela com coluna de protocolo. Rode 'python -m gerid mapear' e ajuste telas.local.json")
            break
        novos = [b for b in linhas_para_brutos(*escolha) if b.get("protocolo") and b["protocolo"] not in vistos]
        if not novos:
            break
        for b in novos:
            vistos.add(b["protocolo"])
        todos += novos
        if not _proxima_pagina(pagina, telas):
            break
        pagina.wait_for_timeout(int(cfg.get("espera_ms", 1500)))
    log.info("Tabela: %d requerimento(s) lidos", len(todos))
    return todos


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
        if isinstance(obj, list):
            obj = obj[int(parte)]
        else:
            obj = (obj or {}).get(parte)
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
        import json
        try:
            valor = _caminho(json.loads(valor), cfg["campo_json"])
        except Exception:
            pass
    return {cfg.get("header", "Authorization"): f"{cfg.get('prefixo', 'Bearer ')}{valor}"}


def ler_por_api(pagina: Page, telas: dict) -> list[dict]:
    """Usa a mesma API que a tela chama. A trava em navegador.py ja barra POST nao autorizado."""
    cfg = telas["api"]
    if not cfg.get("url"):
        raise SystemExit("telas.json > api.url vazio. Rode o modo mapear e preencha telas.local.json")
    ir(pagina, telas["lista"].get("url") or config.GERID_URL)  # garante cookies/token do app
    campos_api = telas.get("campos_api", {})  # campo_nosso -> caminho no item JSON
    headers = _cabecalho_token(pagina, cfg.get("token") or {})
    todos: list[dict] = []
    for n in range(int(cfg.get("max_paginas", 50))):
        params = {}
        if cfg.get("pagina_param"):
            params[cfg["pagina_param"]] = n
        if cfg.get("tamanho_param"):
            params[cfg["tamanho_param"]] = cfg.get("tamanho", 50)
        metodo = cfg.get("metodo", "GET").upper()
        if metodo == "GET":
            resp = pagina.request.get(cfg["url"], params=params, headers=headers)
        else:
            permitidos = telas.get("seguranca", {}).get("posts_de_consulta", [])
            if not any(p and p in cfg["url"] for p in permitidos):
                raise AcaoProibida(f"{metodo} em {cfg['url']} nao esta em seguranca.posts_de_consulta")
            corpo = dict(cfg.get("corpo") or {}, **params)
            resp = pagina.request.fetch(cfg["url"], method=metodo, data=corpo, headers=headers)
        if resp.status in (401, 403):
            from .navegador import SessaoExpirada
            raise SessaoExpirada("API respondeu %s: sessao expirada. Rode: python -m gerid login" % resp.status)
        itens = _caminho(resp.json(), cfg.get("caminho_lista", "")) or []
        if not itens:
            break
        for item in itens:
            if campos_api:
                todos.append({k: _caminho(item, c) for k, c in campos_api.items()})
            else:
                todos.append(item)
        if not cfg.get("pagina_param") or len(itens) < int(cfg.get("tamanho", 50)):
            break
    log.info("API: %d requerimento(s) lidos", len(todos))
    return todos


def ler_requerimentos(pagina: Page, telas: dict) -> list[Requerimento]:
    brutos = ler_por_api(pagina, telas) if telas.get("estrategia") == "api" else ler_por_tabela(pagina, telas)
    reqs = [normalizar(b, telas, config.PRAZO_EXIGENCIA_DIAS) for b in brutos]
    return [r for r in reqs if r]
