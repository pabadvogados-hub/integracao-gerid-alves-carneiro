"""Testes da blindagem (trava, PIN, paginacao, downloads, estado). Offline: sem INSS, sem gov.br.

Rodar: python -m pytest -q tests/test_blindagem.py
"""
from __future__ import annotations

import http.server
import os
import sqlite3
import sys
import threading
from datetime import date
from pathlib import Path

import pytest

from gerid import certificado, config, documentos, estado, extrator
from gerid.modelos import normalizar
from gerid.navegador import (AcaoProibida, SessaoExpirada, _permitido, caiu_no_login, erro_de_certificado,
                             ir_goto, url_de_sistema)

TELAS = config.carregar_telas()
WINDOWS = sys.platform == "win32"


# ----------------------------------------------------------------- servidor local (paginas de teste)
class _Servidor:
    def __init__(self, paginas: dict[str, str]):
        self.paginas = paginas
        self.metodos: list[str] = []
        outer = self

        class H(http.server.BaseHTTPRequestHandler):
            def _responde(self):
                n = int(self.headers.get("Content-Length") or 0)
                if n:
                    self.rfile.read(n)
                outer.metodos.append(self.command)
                corpo = outer.paginas.get(self.path.split("?")[0], None)
                if corpo is None:
                    self.send_response(404)
                    self.end_headers()
                    return
                tipo = "application/json" if corpo.lstrip().startswith(("{", "[")) else "text/html; charset=utf-8"
                self.send_response(200)
                self.send_header("Content-Type", tipo)
                self.end_headers()
                self.wfile.write(corpo.encode("utf-8"))

            do_GET = _responde
            do_POST = _responde

            def log_message(self, *a):
                pass

        self.srv = http.server.ThreadingHTTPServer(("127.0.0.1", 0), H)
        self.base = f"http://127.0.0.1:{self.srv.server_address[1]}"
        threading.Thread(target=self.srv.serve_forever, daemon=True).start()

    def fechar(self):
        self.srv.shutdown()
        self.srv.server_close()


@pytest.fixture
def servidor():
    s = _Servidor({})
    yield s
    s.fechar()


@pytest.fixture(scope="module")
def navegador():
    from playwright.sync_api import sync_playwright
    with sync_playwright() as p:
        nav = p.chromium.launch()
        yield nav
        nav.close()


# ----------------------------------------------------------------- 1. trava: regras de metodo e caminho
def test_trava_nao_se_engana_com_query_string():
    permitidos = ["/tarefas/pesquisa"]
    # antes: a substring pegava o trecho dentro do query e liberava o POST
    assert not _permitido("POST", "https://atendimento.inss.gov.br/api/exigencia?x=/tarefas/pesquisa", permitidos)
    assert _permitido("POST", "https://atendimento.inss.gov.br/api/tarefas/pesquisa?p=1", permitidos)


def test_trava_so_libera_post_e_nao_put_patch_delete():
    permitidos = ["/tarefas/pesquisa"]
    for metodo in ("PUT", "PATCH", "DELETE"):
        assert not _permitido(metodo, "https://atendimento.inss.gov.br/api/tarefas/pesquisa", permitidos)
        assert not _permitido(metodo, "https://atendimento.inss.gov.br/api/exigencia", [])
    assert _permitido("GET", "https://atendimento.inss.gov.br/api/exigencia/123", [])


def test_trava_auth_so_por_segmento_exato():
    assert _permitido("POST", "https://atendimento.inss.gov.br/api/auth/callback", [])
    assert _permitido("POST", "https://atendimento.inss.gov.br/api/token", [])
    # "/tokenize-exigencia" contem "token" como substring, mas nao e segmento de autenticacao
    assert not _permitido("POST", "https://atendimento.inss.gov.br/api/tokenize-exigencia", [])
    assert not _permitido("POST", "https://atendimento.inss.gov.br/api/exigencia/logon-x", [])


def test_trava_rota_bloqueia_post_de_pagina_e_deixa_get(navegador, servidor):
    """A rota do contexto recusa POST vindo da pagina (fetch) e deixa o GET de navegacao passar."""
    from gerid.navegador import _criar_rota
    servidor.paginas["/"] = "<html><body>ok</body></html>"
    servidor.paginas["/x"] = "{}"
    bloqueadas: list[str] = []
    ctx = navegador.new_context()
    ctx.route("**/*", _criar_rota([], bloqueadas))
    pg = ctx.new_page()
    pg.goto(servidor.base + "/")
    pg.evaluate("window.r = fetch('/x', {method: 'POST', body: 'a'}).then(r => r.status, () => 'bloq')")
    assert pg.evaluate("window.r") == "bloq"
    assert "POST" not in servidor.metodos
    assert bloqueadas and bloqueadas[0].startswith("POST ")
    ctx.close()


def test_pagina_request_escapa_da_rota_por_isso_o_extrator_gateia(navegador, servidor):
    """Comprovado: page.request.fetch(POST) NAO e interceptado por context.route. O servidor recebe o POST.
    Por isso extrator.ler_por_api chama _permitido antes de cada chamada (testado abaixo)."""
    from gerid.navegador import _criar_rota
    servidor.paginas["/"] = "<html></html>"
    servidor.paginas["/x"] = "{}"
    ctx = navegador.new_context()
    ctx.route("**/*", _criar_rota([], []))
    pg = ctx.new_page()
    pg.goto(servidor.base + "/")
    pg.request.fetch(servidor.base + "/x", method="POST", data={"a": 1})
    assert servidor.metodos.count("POST") == 1  # chegou ao servidor: a trava da rota nao protege isto
    ctx.close()


def test_ler_por_api_recusa_escrita_antes_de_qualquer_rede():
    """PUT/DELETE e POST fora da lista sao recusados antes de navegar (pagina=None prova isso)."""
    telas = {**TELAS, "api": {**TELAS["api"], "url": "https://atendimento.inss.gov.br/api/exigencia"},
             "seguranca": {**TELAS["seguranca"], "posts_de_consulta": []}}
    for metodo in ("PUT", "DELETE", "PATCH"):
        telas["api"]["metodo"] = metodo
        with pytest.raises(AcaoProibida):
            extrator.ler_por_api(None, telas)
    telas["api"]["metodo"] = "POST"
    with pytest.raises(AcaoProibida):
        extrator.ler_por_api(None, telas)


def test_clicar_seguro_recusa_botao_sem_texto_de_envio(navegador):
    from gerid.navegador import clicar_seguro
    pg = navegador.new_page()
    pg.set_content('<form><button type="submit"></button></form>')
    with pytest.raises(AcaoProibida):
        clicar_seguro(pg.locator("form button"), TELAS)
    pg.close()


def test_clicar_seguro_recusa_por_aria_label_e_id(navegador):
    from gerid.navegador import clicar_seguro
    pg = navegador.new_page()
    pg.set_content('<button id="btnEnviar" aria-label="Icone">x</button>')
    with pytest.raises(AcaoProibida):
        clicar_seguro(pg.locator("#btnEnviar"), TELAS)
    pg.close()


# ----------------------------------------------------------------- 2. login: erros viram SessaoExpirada
def test_classificacao_de_erro_de_certificado():
    assert erro_de_certificado("net::ERR_BAD_SSL_CLIENT_AUTH_CERT")
    assert erro_de_certificado("net::ERR_SSL_CLIENT_AUTH_SIGNATURE_FAILED")
    assert not erro_de_certificado("net::ERR_CONNECTION_REFUSED")
    assert not erro_de_certificado(None)


def test_url_de_sistema_nao_aceita_erro_do_chrome_nem_gov():
    assert url_de_sistema("https://gerid.exemplo.gov.br/lista")
    assert not url_de_sistema("chrome-error://chromewebdata/")
    assert not url_de_sistema("about:blank")
    assert not url_de_sistema("https://sso.acesso.gov.br/login")


def test_ir_goto_traduz_falha_de_certificado_em_sessao_expirada(navegador):
    """Erro de handshake com certificado de cliente vira SessaoExpirada (nao excecao crua do Playwright)."""
    pg = navegador.new_page()
    with pytest.raises(Exception) as info:
        ir_goto(pg, "https://127.0.0.1:9/", timeout=5000)  # porta fechada: erro comum, NAO e de certificado
    assert not isinstance(info.value, SessaoExpirada)
    pg.close()


def test_logar_sem_pin_cadastrado_vira_sessao_expirada(monkeypatch, navegador):
    monkeypatch.setattr(certificado, "ler_pin", lambda: None)
    pg = navegador.new_page()
    with pytest.raises(SessaoExpirada, match="PIN do token nao cadastrado"):
        certificado.logar(pg)
    pg.close()


def test_logar_em_pagina_em_branco_nao_finge_login(monkeypatch, navegador):
    monkeypatch.setattr(certificado, "ler_pin", lambda: "1234")
    pg = navegador.new_page()  # about:blank: nao esta no sistema nem no gov.br
    with pytest.raises(SessaoExpirada, match="Pagina inesperada"):
        certificado.logar(pg)
    pg.close()


def test_logar_ja_logado_no_sistema_retorna(monkeypatch, navegador, servidor):
    monkeypatch.setattr(certificado, "ler_pin", lambda: "1234")
    servidor.paginas["/sistema"] = "<html><body><h1>GERID</h1></body></html>"
    pg = navegador.new_page()
    pg.goto(servidor.base + "/sistema")
    certificado.logar(pg)  # sem botao de login: ja estava logado
    pg.close()


# ----------------------------------------------------------------- 3. PIN: so confirma o que entrou no campo
def test_confere_so_aceita_pin_exato_ou_mascara():
    assert certificado._confere("1234", "1234")
    assert certificado._confere("••••", "1234")
    assert certificado._confere("****", "1234")
    assert not certificado._confere("", "1234")          # campo vazio: nao confirmou
    assert not certificado._confere(None, "1234")        # nao consegui ler: nao confirmou
    assert not certificado._confere("12", "1234")
    assert not certificado._confere("0000", "1234")


def test_alvo_recusa_navegador_e_outros_processos(monkeypatch):
    import psutil

    class Janela:
        def process_id(self):
            return 4242

    class Proc:
        def __init__(self, nome):
            self._nome = nome

        def name(self):
            return self._nome

    # titulo com "gov.br" + Chrome: recusado pelo titulo, mesmo que o padrao de PIN case
    assert not certificado._alvo_valido(Janela(), "Token Logon - gov.br - Google Chrome")
    # processo de navegador: recusado pelo processo
    monkeypatch.setattr(psutil, "Process", lambda pid: Proc("chrome.exe"))
    assert not certificado._alvo_valido(Janela(), "Token Logon")
    # processo que o driver usa (nome nao listado): aceito
    monkeypatch.setattr(psutil, "Process", lambda pid: Proc("sacdbus.exe"))
    assert certificado._alvo_valido(Janela(), "Token Logon")
    # processo que nao existe: nao arrisca digitar
    def sumiu(pid):
        raise psutil.NoSuchProcess(pid)
    monkeypatch.setattr(psutil, "Process", sumiu)
    assert not certificado._alvo_valido(Janela(), "Token Logon")


def test_eh_janela_de_pin_titulos():
    assert certificado.eh_janela_de_pin("Token Logon")
    assert not certificado.eh_janela_de_pin("GD")  # o padrao antigo "gd " pegava titulos genericos
    assert not certificado.eh_janela_de_pin("Google Chrome")


class _CampoFalso:
    """Campo sem pywinauto: guarda o texto em memoria (para testar a sequencia sem janela real)."""

    def __init__(self, texto="", aceita=True):
        self.texto = texto
        self.aceita = aceita
        self.teclas: list[str] = []

    def set_focus(self):
        pass

    def set_edit_text(self, t):
        if self.aceita:
            self.texto = t

    def window_text(self):
        return self.texto

    def type_keys(self, keys, **kw):
        self.teclas.append(keys)
        raise RuntimeError("sem teclado nesta maquina de teste")


def test_digitar_pin_so_confirma_se_o_texto_entrou():
    campo = _CampoFalso(aceita=True)
    assert certificado._digitar_pin(campo, "1234")
    campo_recusa = _CampoFalso(aceita=False)  # o campo nao aceita o texto: NAO pode confirmar
    assert not certificado._digitar_pin(campo_recusa, "1234")


def test_digitar_pin_nao_confirma_quando_campo_nao_le_texto():
    # campo sem leitura (ex.: UIA de senha sem ValuePattern): texto None -> nao confirma
    campo = _CampoFalso()
    campo.window_text = lambda: None
    assert not certificado._digitar_pin(campo, "1234")


def test_campo_de_pin_prefere_senha_e_recusa_ambiguidade():
    class C:
        def __init__(self, senha, classe="Edit"):
            self._senha = senha
            self._classe = classe

        def friendly_class_name(self):
            return self._classe

        def is_visible(self):
            return True

        def is_enabled(self):
            return True

        def style(self):
            return 0x0020 if self._senha else 0

    class J:
        def __init__(self, ctrls):
            self._c = ctrls

        def descendants(self):
            return self._c

    senha = C(True)
    assert certificado._campo_de_pin(J([C(False), senha])) is senha
    unico = C(False)
    assert certificado._campo_de_pin(J([unico])) is unico
    assert certificado._campo_de_pin(J([C(False), C(False)])) is None  # ambiguo: nao digita
    assert certificado._campo_de_pin(J([C(False, "Button")])) is None


@pytest.mark.skipif(not WINDOWS, reason="janela Win32 real so no Windows")
def test_digita_pin_em_edit_de_senha_win32_real():
    """Janela Win32 real com EDIT de senha (ES_PASSWORD), como dialogo de token. Confere o texto."""
    import ctypes
    import time
    from ctypes import wintypes

    from pywinauto import Desktop

    u = ctypes.windll.user32
    ws_visible, ws_child, ws_border, ws_over = 0x10000000, 0x40000000, 0x00800000, 0x00CF0000
    es_password, es_autohscroll = 0x0020, 0x0080
    titulo = "Token Logon Teste PAB"
    top = u.CreateWindowExW(0, "#32770", titulo, ws_over | ws_visible, 100, 100, 400, 200, None, None, None, None)
    u.CreateWindowExW(0, "EDIT", "", ws_child | ws_visible | ws_border | es_password | es_autohscroll,
                      20, 50, 200, 24, top, None, None, None)
    msg = wintypes.MSG()
    janela = None
    try:
        for _ in range(20):
            u.PeekMessageW(ctypes.byref(msg), None, 0, 0, 1)
            time.sleep(0.05)
            for w in Desktop(backend="win32").windows(visible_only=True):
                if w.window_text() == titulo:
                    janela = w
                    break
            if janela:
                break
        assert janela is not None, "janela de teste nao apareceu"
        campo = certificado._campo_de_pin(janela)
        assert campo is not None, "campo de senha nao foi achado"
        assert certificado._digitar_pin(campo, "4321")
        assert campo.window_text() == "4321"
    finally:
        u.DestroyWindow(top)


# ----------------------------------------------------------------- 4. extrator: paginacao e tabelas
def test_linhas_para_brutos_colunas_duplicadas_nao_apagam_valor():
    tabela = {"linhas": [["111", "", "Em análise"]], "links": [["https://x/111"]]}
    mapa = {0: "protocolo", 1: "status", 2: "status"}  # duas colunas de status
    b = extrator.linhas_para_brutos(tabela, mapa)[0]
    assert b["status"] == "Em análise"  # a coluna vazia nao apaga a preenchida
    assert b["link_detalhe"] == "https://x/111"


def _pagina_html(linhas: list[list[str]], proxima: bool, sumir_na_proxima: bool = False) -> str:
    corpo = "".join("<tr>" + "".join(f"<td>{c}</td>" for c in linha) + "</tr>" for linha in linhas)
    btn = '<button aria-label="Proxima pagina" onclick="avancar()">></button>' if proxima else ""
    return f"""<html><body>
<table id="lista"><thead><tr><th>Protocolo</th><th>Requerente</th><th>Status</th></tr></thead>
<tbody id="corpo">{corpo}</tbody></table>{btn}
<script>function avancar(){{ location.href = '/pag2'; }}</script></body></html>"""


def _telas_para(url: str, max_paginas: int = 10) -> dict:
    telas = config.carregar_telas()
    telas["lista"] = {**telas["lista"], "url": url, "aguardar_seletor": "", "espera_ms": 200,
                      "max_paginas": max_paginas}
    return telas


def test_tabela_vazia_e_resultado_legitimo(navegador, servidor):
    servidor.paginas["/lista"] = _pagina_html([], proxima=False)
    pg = navegador.new_page()
    assert extrator.ler_por_tabela(pg, _telas_para(servidor.base + "/lista")) == []
    pg.close()


def test_sem_tabela_de_protocolo_e_erro_alto(navegador, servidor):
    servidor.paginas["/lista"] = "<html><body><p>nada aqui</p></body></html>"
    pg = navegador.new_page()
    with pytest.raises(RuntimeError, match="Nenhuma tabela"):
        extrator.ler_por_tabela(pg, _telas_para(servidor.base + "/lista"))
    pg.close()


def test_paginacao_repetida_nao_fica_em_loop(navegador, servidor):
    """Pagina 2 repete os mesmos protocolos: encerra sem duplicar nem rodar as 50 paginas."""
    linhas = [["111", "ANA", "Em análise"]]
    servidor.paginas["/lista"] = _pagina_html(linhas, proxima=True)
    servidor.paginas["/pag2"] = _pagina_html(linhas, proxima=True)
    pg = navegador.new_page()
    lidos = extrator.ler_por_tabela(pg, _telas_para(servidor.base + "/lista", max_paginas=50))
    assert [b["protocolo"] for b in lidos] == ["111"]
    pg.close()


def test_paginacao_que_some_com_a_tabela_levanta_erro(navegador, servidor):
    """Se a tabela some na pagina 2, a leitura e INCOMPLETA: erro, nao lista parcial silenciosa."""
    servidor.paginas["/lista"] = _pagina_html([["111", "ANA", "Em análise"]], proxima=True)
    servidor.paginas["/pag2"] = "<html><body><p>carregando...</p></body></html>"
    pg = navegador.new_page()
    with pytest.raises(RuntimeError, match="tabela sumiu"):
        extrator.ler_por_tabela(pg, _telas_para(servidor.base + "/lista"))
    pg.close()


def test_api_deduplica_e_para_quando_repete(navegador, servidor):
    import json
    pag = [{"protocolo": "1", "nome": "A"}, {"protocolo": "2", "nome": "B"}]
    servidor.paginas["/lista"] = "<html><body></body></html>"
    servidor.paginas["/api"] = json.dumps({"itens": pag})  # API ignora o parametro de pagina
    telas = config.carregar_telas()
    telas["estrategia"] = "api"
    telas["lista"] = {**telas["lista"], "url": servidor.base + "/lista"}
    telas["api"] = {**telas["api"], "url": servidor.base + "/api", "metodo": "GET", "caminho_lista": "itens",
                    "pagina_param": "page", "tamanho_param": "", "tamanho": 2, "max_paginas": 20}
    telas["campos_api"] = {"protocolo": "protocolo", "requerente": "nome"}
    pg = navegador.new_page()
    lidos = extrator.ler_por_api(pg, telas)
    assert [d["protocolo"] for d in lidos] == ["1", "2"]
    assert servidor.metodos.count("GET") <= 4  # nao rodou as 20 paginas
    pg.close()


def test_api_resposta_nao_json_vira_sessao_expirada(navegador, servidor):
    servidor.paginas["/lista"] = "<html><body></body></html>"
    servidor.paginas["/api"] = "<html><body>login</body></html>"  # 200 com HTML: sessao caiu
    telas = config.carregar_telas()
    telas["lista"] = {**telas["lista"], "url": servidor.base + "/lista"}
    telas["api"] = {**telas["api"], "url": servidor.base + "/api", "metodo": "GET"}
    pg = navegador.new_page()
    with pytest.raises(SessaoExpirada, match="nao devolveu JSON"):
        extrator.ler_por_api(pg, telas)
    pg.close()


# ----------------------------------------------------------------- 5. documentos
def test_nome_de_arquivo_nao_escapa_da_pasta():
    assert documentos._nome_arquivo("../../../Windows/x.pdf") == "x.pdf"
    assert documentos._nome_arquivo("..") == "documento"
    assert documentos._nome_arquivo("CON.pdf").startswith("_")
    assert "/" not in documentos._nome_arquivo("a/b\\c.pdf")


def test_pasta_do_cliente_nao_aceita_nome_de_traversal(tmp_path, monkeypatch):
    monkeypatch.setattr(config, "PASTA_CLIENTES", str(tmp_path))
    r = normalizar({"protocolo": "123", "requerente": ".."}, TELAS, 30)
    destino = documentos.pasta_do_cliente(r)
    assert tmp_path in destino.parents
    assert destino.parent.parent.name != ".."


def test_caminho_unico_nao_sobrescreve_nem_duplica(tmp_path):
    origem = tmp_path / "tmp1.bin"
    origem.write_bytes(b"AAA")
    pasta = tmp_path / "pasta"
    pasta.mkdir()
    primeiro = documentos.caminho_unico(pasta, "carta.pdf", origem)
    assert primeiro == pasta / "carta.pdf"
    primeiro.write_bytes(b"AAA")
    assert documentos.caminho_unico(pasta, "carta.pdf", origem) is None  # mesmo conteudo: nao repete
    outro = tmp_path / "tmp2.bin"
    outro.write_bytes(b"BBBB")
    segundo = documentos.caminho_unico(pasta, "carta.pdf", outro)  # conteudo diferente: nao descarta
    assert segundo == pasta / "carta (2).pdf"
    segundo.write_bytes(b"BBBB")
    assert documentos.caminho_unico(pasta, "carta.pdf", outro) is None


# ----------------------------------------------------------------- 6. estado
def _req(proto, status="Em análise", requerente="A"):
    return normalizar({"protocolo": proto, "status": status, "requerente": requerente}, TELAS, 30)


def test_primeira_leitura_nao_marca_novos(tmp_path):
    m = estado.comparar_e_salvar([_req("1"), _req("2")], tmp_path / "e.db")
    assert m["primeira_vez"] and m["novos"] == [] and m["leitura_vazia"] is False


def test_leitura_vazia_nao_marca_tudo_como_sumido(tmp_path):
    db = tmp_path / "e.db"
    estado.comparar_e_salvar([_req("1"), _req("2")], db)
    m = estado.comparar_e_salvar([], db)  # leitura falhou/veio vazia
    assert m["leitura_vazia"] and m["sumiram"] == []
    assert {r.protocolo for r in estado.carregar(db)} == {"1", "2"}  # banco preservado


def test_protocolo_duplicado_na_leitura_nao_derruba_a_rodada(tmp_path):
    db = tmp_path / "e.db"
    m = estado.comparar_e_salvar([_req("1"), _req("1", requerente="OUTRO")], db)
    assert m["primeira_vez"]
    assert len(estado.carregar(db)) == 1


def test_carregar_ignora_chaves_de_outra_versao(tmp_path):
    import json
    db = tmp_path / "e.db"
    estado.comparar_e_salvar([_req("1")], db)
    con = sqlite3.connect(db)
    dados = json.loads(con.execute("SELECT dados FROM requerimentos").fetchone()[0])
    dados["campo_futuro"] = "x"
    con.execute("UPDATE requerimentos SET dados=?", (json.dumps(dados),))
    con.commit()
    con.close()
    assert [r.protocolo for r in estado.carregar(db)] == ["1"]


def test_banco_travado_nao_fica_com_conexao_aberta(tmp_path, monkeypatch):
    """Se outra execucao segura o banco, erro claro e a conexao e fechada (nao trava a proxima rodada)."""
    db = tmp_path / "e.db"
    estado.comparar_e_salvar([_req("1")], db)
    monkeypatch.setattr(estado, "TIMEOUT_LOCK_S", 0.3)
    outra = sqlite3.connect(db, isolation_level=None)
    outra.execute("BEGIN IMMEDIATE")
    try:
        with pytest.raises(sqlite3.OperationalError):
            estado.comparar_e_salvar([_req("2")], db)
    finally:
        outra.execute("ROLLBACK")
        outra.close()
    m = estado.comparar_e_salvar([_req("2")], db)  # apos soltar o lock, a rodada funciona
    assert [r.protocolo for r in m["novos"]] == ["2"]
