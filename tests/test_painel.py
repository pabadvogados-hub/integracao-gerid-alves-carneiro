"""Testes do painel HTML (offline, banco SQLite temporario com dados ficticios). Rodar: python -m pytest -q"""
import json
import re

import pytest

from gerid import config, estado, painel
from gerid.modelos import normalizar

TELAS = config.carregar_telas()
BLOCO_DADOS = re.compile(r'<script id="dados" type="application/json">(.*?)</script>', re.S)
INJECAO = "</script><b>Teste</b><script>alert(1)</script>"


def req(protocolo, status, **kw):
    return normalizar({"protocolo": protocolo, "status": status, **kw}, TELAS, 30)


@pytest.fixture
def banco(tmp_path):
    caminho = tmp_path / "gerid_teste.db"
    # 1a leitura
    estado.comparar_e_salvar([
        req("PROT-0001", "Em análise", requerente="Fulano de Teste", servico="Aposentadoria Ficticia",
            cpf="123.456.789-09"),
        req("PROT-0002", "Em análise", requerente="Beltrano Teste", servico="BPC Ficticio"),
        req("PROT-0003", "Concluída - Indeferida", requerente="Ciclano Teste", servico="Salário-maternidade"),
        req("PROT-0004", "Em análise", requerente=INJECAO, servico="Auxílio ficticio"),
    ], caminho)
    # 2a leitura: 0001 e 0002 viram exigencia (prazo ja vencido), 0004 deferido
    estado.comparar_e_salvar([
        req("PROT-0001", "Exigência", requerente="Fulano de Teste", servico="Aposentadoria Ficticia",
            prazo="01/01/2000", cpf="123.456.789-09"),
        req("PROT-0002", "Exigência", requerente="Beltrano Teste", servico="BPC Ficticio", prazo="01/01/2000"),
        req("PROT-0003", "Concluída - Indeferida", requerente="Ciclano Teste", servico="Salário-maternidade"),
        req("PROT-0004", "Concluída - Deferida", requerente=INJECAO, servico="Auxílio ficticio"),
    ], caminho)
    return caminho


def gerar_html(banco, tmp_path):
    destino = painel.gerar(banco, destino=tmp_path / "painel.html")
    return destino, destino.read_text(encoding="utf-8")


def dados_embutidos(html):
    m = BLOCO_DADOS.search(html)
    assert m, "bloco de dados nao encontrado"
    return json.loads(m.group(1))


def test_gera_arquivo_autocontido(banco, tmp_path):
    destino, html = gerar_html(banco, tmp_path)
    assert destino.exists() and destino == tmp_path / "painel.html"
    assert html.startswith("<!doctype html>")
    assert "<style>" in html and "<script>" in html
    # sem CDN nem recurso externo
    assert 'src="http' not in html and 'href="http' not in html
    assert "<script src" not in html


def test_contem_os_dados(banco, tmp_path):
    _, html = gerar_html(banco, tmp_path)
    dados = dados_embutidos(html)
    assert dados["contagem"]["total"] == 4
    assert dados["contagem"]["exigencia"] == 2
    assert dados["contagem"]["urgentes"] == 2
    assert dados["contagem"]["concedido"] == 1
    assert dados["contagem"]["indeferido"] == 1
    assert dados["contagem"]["analise"] == 0
    assert dados["ultima_leitura"] != ""
    protocolos = [r["protocolo"] for r in dados["requerimentos"]]
    assert sorted(protocolos) == ["PROT-0001", "PROT-0002", "PROT-0003", "PROT-0004"]
    urgentes = [r for r in dados["requerimentos"] if r["urgente"]]
    assert {r["protocolo"] for r in urgentes} == {"PROT-0001", "PROT-0002"}
    assert all(r["aviso"] == "VENCIDA" for r in urgentes)


def test_escapa_fechamento_de_script(banco, tmp_path):
    _, html = gerar_html(banco, tmp_path)
    # o texto malicioso aparece escapado e nao fecha o bloco de dados
    assert "<\\/script>" in html
    m = BLOCO_DADOS.search(html)
    assert "<\\/script>" in m.group(1)
    assert "</script>" not in m.group(1)
    # e o valor original volta intacto ao ler o JSON
    dados = dados_embutidos(html)
    nomes = {r["requerente"] for r in dados["requerimentos"]}
    assert INJECAO in nomes


def test_historico_em_ordem_decrescente(banco, tmp_path):
    _, html = gerar_html(banco, tmp_path)
    dados = dados_embutidos(html)
    hist = dados["historico"]
    assert len(hist) == 3
    assert {h["protocolo"] for h in hist} == {"PROT-0001", "PROT-0002", "PROT-0004"}
    quandos = [h["quando"] for h in hist]
    assert quandos == sorted(quandos, reverse=True)
    deferido = next(h for h in hist if h["protocolo"] == "PROT-0004")
    assert deferido["de"] == "Em análise" and deferido["para"] == "Concluída - Deferida"
    assert deferido["requerente"] == INJECAO


def test_cpf_nao_vai_para_o_html(banco, tmp_path):
    _, html = gerar_html(banco, tmp_path)
    assert "123.456.789-09" not in html
    assert "123.456.789-09" not in json.dumps(dados_embutidos(html))


def test_textos_visiveis_estao_no_html(banco, tmp_path):
    _, html = gerar_html(banco, tmp_path)
    assert "Painel de requerimentos INSS" in html
    assert "Fulano de Teste" in html  # vem no JSON embutido
    assert 'id="busca"' in html and 'id="cabecalho"' in html and 'id="linha"' in html


def test_banco_inexistente_erra_com_mensagem(tmp_path):
    with pytest.raises(FileNotFoundError):
        painel.gerar(tmp_path / "nao_existe.db", destino=tmp_path / "x.html")
    assert not (tmp_path / "x.html").exists()


def test_banco_sem_registros_gera_pagina_vazia(tmp_path):
    vazio = tmp_path / "vazio.db"
    estado.comparar_e_salvar([], vazio)
    _, html = gerar_html(vazio, tmp_path)
    dados = dados_embutidos(html)
    assert dados["contagem"]["total"] == 0
    assert dados["requerimentos"] == [] and dados["historico"] == []
