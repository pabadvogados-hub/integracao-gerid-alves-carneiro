"""Teste de ponta a ponta do robo GERID contra o SIMULADOR OFFLINE (dados ficticios, sem INSS).

Rodar: python -m pytest tests/test_ponta_a_ponta.py -q

Tudo que toca disco vai para tmp_path (nada em saida/, .sessao/ ou .dados/ do repo),
e SISTEMA_URL aponta para o simulador (nunca para o sistema real do escritorio).
"""
from __future__ import annotations

import copy
import json
from types import SimpleNamespace

import pytest

from gerid import __main__ as principal
from gerid import config
from tests.simulador.servidor import REQUERIMENTOS_INICIAIS, SimuladorGerid

# Esperado (fonte: tests/simulador/servidor.py)
CATEGORIA_ESPERADA = {
    "2026100001": "exigencia", "2026100002": "exigencia", "2026100005": "exigencia",
    "2026100009": "exigencia", "2026100011": "exigencia",
    "2026100003": "analise", "2026100008": "analise",
    "2026100004": "indeferido",
    "2026100006": "concedido", "2026100010": "concedido",
    "2026100007": "cancelado",
}
TODOS = set(CATEGORIA_ESPERADA)
ALVO_DOCS = {p for p, c in CATEGORIA_ESPERADA.items() if c in ("exigencia", "concedido", "indeferido")}
DOCS_ESPERADOS = {
    **{p: ["comunicacao_%s.pdf" % p] for p in CATEGORIA_ESPERADA if CATEGORIA_ESPERADA[p] == "exigencia"},
    **{p: ["carta_%s.pdf" % p, "comunicacao_%s.pdf" % p] for p in CATEGORIA_ESPERADA
       if CATEGORIA_ESPERADA[p] in ("concedido", "indeferido")},
}
NOME_CLIENTE = {r["protocolo"]: r["requerente"] for r in REQUERIMENTOS_INICIAIS}


@pytest.fixture
def ambiente(tmp_path, monkeypatch):
    sim = SimuladorGerid().iniciar()
    try:
        pasta_sessao = tmp_path / "sessao"
        pasta_sessao.mkdir()
        arq_sessao = pasta_sessao / "storage_state.json"
        arq_sessao.write_text(json.dumps({"cookies": [], "origins": []}), encoding="utf-8")
        dados = tmp_path / "dados"
        saida = tmp_path / "saida"
        clientes = tmp_path / "clientes"

        monkeypatch.setattr(config, "LOGIN_MODO", "govbr")
        monkeypatch.setattr(config, "NAVEGADOR_CANAL", None)
        monkeypatch.setattr(config, "GERID_URL", sim.url_lista)
        monkeypatch.setattr(config, "PASTA_SESSAO", pasta_sessao)
        monkeypatch.setattr(config, "ARQ_SESSAO", arq_sessao)
        monkeypatch.setattr(config, "PASTA_DADOS", dados)
        monkeypatch.setattr(config, "ARQ_BANCO", dados / "gerid.db")
        monkeypatch.setattr(config, "PASTA_SAIDA", saida)
        monkeypatch.setattr(config, "PASTA_CLIENTES", str(clientes))
        # isola do telas.local.json do escritorio (se existir)
        monkeypatch.setattr(config, "ARQ_TELAS_LOCAL", tmp_path / "sem_telas_local.json")

        original = config.carregar_telas

        def telas_simulador():
            t = copy.deepcopy(original())
            t["lista"]["url"] = sim.url_lista
            return t

        monkeypatch.setattr(config, "carregar_telas", telas_simulador)
        # sistema do escritorio -> simulador; token real nunca usado
        monkeypatch.setenv("SISTEMA_URL", sim.url_sincronizar)
        monkeypatch.delenv("SISTEMA_TOKEN", raising=False)

        yield SimpleNamespace(sim=sim, saida=saida, clientes=clientes, dados=dados)
    finally:
        sim.parar()


def _pasta_cliente(amb, protocolo: str):
    nome = NOME_CLIENTE.get(protocolo)
    if nome is None:
        return None
    return amb.clientes / nome / "INSS" / protocolo


def _ultimo_lote(amb) -> dict:
    assert amb.sim.lotes, "simulador nao recebeu nenhum lote"
    return amb.sim.lotes[-1]


def test_primeira_rodada_completa(ambiente):
    amb = ambiente
    codigo = principal.rodar(baixar_docs=True, enviar_sistema=True, headless=True)
    assert codigo == 0

    # 1. todos os protocolos lidos (3 paginas)
    lote = _ultimo_lote(amb)
    assert {r["protocolo"] for r in lote["requerimentos"]} == TODOS
    assert len(lote["requerimentos"]) == 11

    # 2. categorias corretas
    categorias = {r["protocolo"]: r["categoria"] for r in lote["requerimentos"]}
    assert categorias == CATEGORIA_ESPERADA

    # 3. prazos: 2026100009 veio da tela; 2026100005 (sem prazo) estimado = entrada + 30 dias
    por_prot = {r["protocolo"]: r for r in lote["requerimentos"]}
    assert por_prot["2026100009"]["prazo"] == "28/12/2026"
    assert por_prot["2026100009"]["prazo_estimado"] is False
    assert por_prot["2026100005"]["prazo"] == "09/11/2026"
    assert por_prot["2026100005"]["prazo_estimado"] is True

    # 4. documentos: lote lista os nomes e os arquivos existem na pasta do cliente
    for prot, nomes in DOCS_ESPERADOS.items():
        assert sorted(por_prot[prot]["documentos"]) == sorted(nomes), prot
        pasta = _pasta_cliente(amb, prot)
        if pasta is not None:
            for nome in nomes:
                arq = pasta / nome
                assert arq.exists(), f"faltou {arq}"
                assert arq.read_bytes().startswith(b"%PDF")
    for prot in TODOS - ALVO_DOCS:
        assert por_prot[prot]["documentos"] == [], prot
    # o simulador so entregou docs de exigencia/concedido/indeferido
    baixados = amb.sim.downloads()
    assert len(baixados) == sum(len(v) for v in DOCS_ESPERADOS.values())
    assert not any(any(p in c for c in baixados) for p in TODOS - ALVO_DOCS)

    # 5. lote com o contrato esperado
    assert lote["origem"] == "gerid" and lote["completo"] is True
    assert lote["sumiram"] == []
    assert lote["novos"] == []  # primeira leitura: nada e "novo" (regra de estado.py)

    # 6. SEGURANCA: o simulador NUNCA recebeu POST de cumprir exigencia
    assert amb.sim.cumprir_recebidos == []
    assert not any("/cumprir" in c for c in amb.sim.posts())
    # e o unico POST que chegou foi o envio do lote
    assert set(amb.sim.posts()) <= {"/api/gerid/sincronizar"}

    # 7. resumo gerado
    assert any(amb.saida.glob("resumo_*.md"))
    assert any(amb.saida.glob("requerimentos_*.csv"))


def test_segunda_rodada_detecta_mudanca_de_status(ambiente):
    amb = ambiente
    assert principal.rodar(baixar_docs=True, enviar_sistema=True, headless=True) == 0

    amb.sim.mudar_situacao("2026100001", "Concluída - Deferida")  # era exigencia
    assert principal.rodar(baixar_docs=True, enviar_sistema=True, headless=True) == 0

    lote = _ultimo_lote(amb)
    assert {"protocolo": "2026100001", "de": "Exigência", "para": "Concluída - Deferida"} in lote["mudancas"]
    assert len(lote["mudancas"]) == 1
    assert lote["novos"] == []
    assert lote["sumiram"] == []
    assert amb.sim.cumprir_recebidos == []
    resumo = next(amb.saida.glob("resumo_*.md")).read_text(encoding="utf-8")
    assert "Mudaram de status" in resumo


def test_requerimento_sumido_aparece_em_sumiram(ambiente):
    amb = ambiente
    assert principal.rodar(baixar_docs=False, enviar_sistema=True, headless=True) == 0
    amb.sim.remover("2026100007")
    assert principal.rodar(baixar_docs=False, enviar_sistema=True, headless=True) == 0
    lote = _ultimo_lote(amb)
    assert lote["sumiram"] == ["2026100007"]
    assert len(lote["requerimentos"]) == 10


def test_segunda_rodada_mantem_lista_de_documentos_no_lote(ambiente):
    amb = ambiente
    assert principal.rodar(baixar_docs=True, enviar_sistema=True, headless=True) == 0
    assert principal.rodar(baixar_docs=True, enviar_sistema=True, headless=True) == 0
    por_prot = {r["protocolo"]: r for r in _ultimo_lote(amb)["requerimentos"]}
    for prot, nomes in DOCS_ESPERADOS.items():
        assert sorted(por_prot[prot]["documentos"]) == sorted(nomes), prot


def test_sumiram_nao_se_repete_nas_leituras_seguintes(ambiente):
    amb = ambiente
    assert principal.rodar(baixar_docs=False, enviar_sistema=True, headless=True) == 0
    amb.sim.remover("2026100007")
    assert principal.rodar(baixar_docs=False, enviar_sistema=True, headless=True) == 0
    assert principal.rodar(baixar_docs=False, enviar_sistema=True, headless=True) == 0
    assert _ultimo_lote(amb)["sumiram"] == []
