"""MODO MAPEAR - roda UMA vez com a advogada, para o robo aprender as telas reais.

A advogada navega normalmente (lista de requerimentos, um requerimento em exigencia, a aba de
documentos). O robo so OBSERVA e anota, com dados pessoais mascarados:
  - cada tela visitada: endereco, titulo, cabecalhos das tabelas e textos dos botoes
  - cada resposta JSON da API interna: endereco, metodo e o esqueleto (chaves e tipos)
Saida: saida/mapa_AAAAMMDD_HHMM.json e .md -> base para preencher telas.local.json.
Nada e clicado pelo robo neste modo.
"""
from __future__ import annotations

import json
from datetime import datetime

from playwright.sync_api import sync_playwright

from . import config
from .mascara import estrutura, mascarar_texto, mascarar_url
from .navegador import caiu_no_login

JS_TELA = """
() => {
  const tabelas = [...document.querySelectorAll('table')].map((t, i) => ({
    indice: i,
    id: t.id || null,
    classes: t.className || null,
    cabecalhos: [...t.querySelectorAll('thead th, tr:first-child th')].map(th => th.innerText.trim()).filter(Boolean),
    linhas: t.querySelectorAll('tbody tr').length,
  }));
  const grades = [...document.querySelectorAll('[role=grid], [role=table], mat-table, p-table, .datatable')]
    .map(g => ({tag: g.tagName.toLowerCase(), classes: g.className || null,
      cabecalhos: [...g.querySelectorAll('[role=columnheader], mat-header-cell, th')].map(h => h.innerText.trim()).filter(Boolean)}));
  const botoes = [...document.querySelectorAll('button, a[role=button], a.btn, input[type=submit]')]
    .map(b => (b.innerText || b.value || b.getAttribute('aria-label') || '').trim()).filter(Boolean);
  const menus = [...document.querySelectorAll('nav a, [role=menuitem], .menu a, aside a')]
    .map(a => ({texto: a.innerText.trim(), href: a.getAttribute('href')})).filter(m => m.texto);
  return {titulo: document.title, h1: [...document.querySelectorAll('h1,h2')].map(h => h.innerText.trim()).slice(0, 6),
          tabelas, grades, botoes: [...new Set(botoes)].slice(0, 60), menus: menus.slice(0, 60)};
}
"""


def main() -> None:
    if not config.ARQ_SESSAO.exists():
        raise SystemExit("Rode antes: python -m gerid login  (com certificado: entra sozinho e salva a sessao)")
    config.garantir_pastas()
    telas_vistas: dict[str, dict] = {}
    apis: dict[str, dict] = {}

    def anotar_tela(pagina):
        try:
            if caiu_no_login(pagina.url):
                return
            dados = pagina.evaluate(JS_TELA)
        except Exception:
            return
        chave = mascarar_url(pagina.url)
        dados["h1"] = [mascarar_texto(h) for h in dados.get("h1", [])]
        dados["botoes"] = [mascarar_texto(b) for b in dados.get("botoes", [])]
        for m in dados.get("menus", []):
            m["texto"] = mascarar_texto(m["texto"])
            m["href"] = mascarar_url(m["href"] or "")
        dados["titulo"] = mascarar_texto(dados.get("titulo", ""))
        telas_vistas[chave] = dados
        print(f"  tela: {chave}  ({len(dados['tabelas'])} tabela(s))")

    def anotar_resposta(resp):
        try:
            tipo = resp.headers.get("content-type", "")
            if "json" not in tipo or caiu_no_login(resp.url):
                return
            corpo = resp.json()
        except Exception:
            return
        req = resp.request
        chave = f"{req.method} {mascarar_url(resp.url)}"
        if chave in apis:
            apis[chave]["vezes"] += 1
            return
        corpo_req = None
        if req.method != "GET" and req.post_data:
            try:
                corpo_req = estrutura(json.loads(req.post_data))
            except Exception:
                corpo_req = "(nao-JSON)"
        apis[chave] = {"metodo": req.method, "url": mascarar_url(resp.url), "status": resp.status,
                       "corpo_enviado": corpo_req, "resposta": estrutura(corpo), "vezes": 1}
        print(f"  api : {chave}")

    with sync_playwright() as p:
        nav = p.chromium.launch(headless=False, channel=config.NAVEGADOR_CANAL)
        ctx = nav.new_context(storage_state=str(config.ARQ_SESSAO), locale="pt-BR")
        pagina = ctx.new_page()
        pagina.on("response", anotar_resposta)
        pagina.on("load", lambda: anotar_tela(pagina))
        pagina.goto(config.GERID_URL)
        print("\nNAVEGUE no sistema: lista de requerimentos, abra 1 em exigencia, veja a aba de documentos.")
        print("A cada tela nova, aperte ENTER aqui para anotar (telas de app moderno nao recarregam).")
        print("Digite 'fim' + ENTER para encerrar.\n")
        while True:
            cmd = input("> ").strip().lower()
            anotar_tela(pagina)
            if cmd == "fim":
                break
        ctx.storage_state(path=str(config.ARQ_SESSAO))
        nav.close()

    carimbo = datetime.now().strftime("%Y%m%d_%H%M")
    mapa = {"gerado_em": carimbo, "telas": telas_vistas, "apis": apis}
    arq_json = config.PASTA_SAIDA / f"mapa_{carimbo}.json"
    arq_json.write_text(json.dumps(mapa, ensure_ascii=False, indent=2), encoding="utf-8")
    arq_md = config.PASTA_SAIDA / f"mapa_{carimbo}.md"
    arq_md.write_text(_relatorio(mapa), encoding="utf-8")
    print(f"\nMapa salvo: {arq_json}\nResumo:     {arq_md}")


def _relatorio(mapa: dict) -> str:
    linhas = [f"# Mapa do GERID ({mapa['gerado_em']})", "", "## Telas", ""]
    for url, t in mapa["telas"].items():
        linhas.append(f"### {t.get('titulo') or url}")
        linhas.append(f"- endereco: `{url}`")
        for tb in t["tabelas"]:
            if tb["cabecalhos"]:
                linhas.append(f"- tabela #{tb['indice']} ({tb['linhas']} linhas): {' | '.join(tb['cabecalhos'])}")
        for g in t["grades"]:
            if g["cabecalhos"]:
                linhas.append(f"- grade <{g['tag']}>: {' | '.join(g['cabecalhos'])}")
        if t["botoes"]:
            linhas.append(f"- botoes: {', '.join(t['botoes'][:25])}")
        linhas.append("")
    linhas += ["## APIs internas (JSON)", ""]
    for chave, a in mapa["apis"].items():
        linhas.append(f"- `{chave}` (status {a['status']}, {a['vezes']}x)")
    return "\n".join(linhas) + "\n"


if __name__ == "__main__":
    main()
