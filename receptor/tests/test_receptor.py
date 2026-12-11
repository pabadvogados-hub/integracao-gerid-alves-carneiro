"""Testes do receptor do GERID (lado do sistema).

Monta um pacote minimo com a mesma forma do sistema do escritorio (app/database.py,
app/deps.py, app/routers/), copia para dentro os arquivos REAIS do receptor e testa
contra SQLite (arquivo temporario). Dados de exemplo ficticios.

Rodar:  python -m pytest receptor/tests -q
"""
import importlib
import shutil
import sys
from datetime import date, timedelta
from pathlib import Path

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlalchemy import create_engine

RECEPTOR = Path(__file__).resolve().parents[1]
BACKEND = RECEPTOR / "backend"
TOKEN_ROBO = "token-do-robo-de-teste"
LOGIN = {"X-Test-User": "advogada@exemplo.com"}
AUTH_ROBO = {"Authorization": f"Bearer {TOKEN_ROBO}"}

STUB_DATABASE = '''
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine
from sqlalchemy.orm import DeclarativeBase
from sqlalchemy.pool import NullPool


class Base(DeclarativeBase):
    pass


SessionLocal = None


def configurar(url):
    global SessionLocal
    engine = create_async_engine(url, poolclass=NullPool)
    SessionLocal = async_sessionmaker(engine, class_=AsyncSession, expire_on_commit=False)


async def get_db():
    async with SessionLocal() as session:
        yield session
'''

STUB_DEPS = '''
from fastapi import Header, HTTPException


async def usuario_atual(x_test_user: str | None = Header(default=None)):
    if not x_test_user:
        raise HTTPException(401, "Sem login")
    return x_test_user
'''


@pytest.fixture(scope="module")
def pacote(tmp_path_factory):
    raiz = tmp_path_factory.mktemp("sistema")
    app_dir = raiz / "app_teste"
    (app_dir / "routers").mkdir(parents=True)
    (app_dir / "__init__.py").write_text("", encoding="utf-8")
    (app_dir / "routers" / "__init__.py").write_text("", encoding="utf-8")
    (app_dir / "database.py").write_text(STUB_DATABASE, encoding="utf-8")
    (app_dir / "deps.py").write_text(STUB_DEPS, encoding="utf-8")
    shutil.copy(BACKEND / "gerid_models.py", app_dir / "gerid_models.py")
    shutil.copy(BACKEND / "gerid_router.py", app_dir / "routers" / "gerid_router.py")
    sys.path.insert(0, str(raiz))
    router_mod = importlib.import_module("app_teste.routers.gerid_router")
    db_mod = importlib.import_module("app_teste.database")
    return router_mod, db_mod


@pytest.fixture
def cliente(pacote, tmp_path, monkeypatch):
    _router_mod, db_mod = pacote
    arquivo = tmp_path / "teste.db"
    db_mod.configurar(f"sqlite+aiosqlite:///{arquivo}")
    sync = create_engine(f"sqlite:///{arquivo}")
    db_mod.Base.metadata.create_all(sync)
    sync.dispose()
    monkeypatch.setenv("GERID_SYNC_TOKEN", TOKEN_ROBO)
    monkeypatch.delenv("GERID_URGENTE_DIAS", raising=False)
    monkeypatch.delenv("GERID_ATRASO_HORAS", raising=False)
    app = FastAPI()
    app.include_router(pacote[0].router)
    with TestClient(app) as c:
        yield c


# ---------------------------------------------------------------- exemplos ficticios

def dmy(dias):
    return (date.today() + timedelta(days=dias)).strftime("%d/%m/%Y")


def req(protocolo, **kw):
    base = {
        "protocolo": protocolo, "requerente": "FULANO EXEMPLO", "cpf": "000.000.000-00",
        "servico": "Aposentadoria por idade", "status": "Em análise", "categoria": "analise",
        "data_entrada": "01/10/2026", "ultima_atualizacao": "05/12/2026", "prazo": None,
        "prazo_estimado": False, "unidade": "APS EXEMPLO", "documentos": [],
    }
    base.update(kw)
    return base


def lote(reqs, completo=True, **extra):
    corpo = {"origem": "gerid", "lido_em": "2026-12-11T07:00:00", "completo": completo,
             "requerimentos": reqs, "mudancas": [], "novos": [], "sumiram": []}
    corpo.update(extra)
    return corpo


def enviar(c, corpo, token=TOKEN_ROBO):
    return c.post("/api/gerid/sincronizar", json=corpo, headers={"Authorization": f"Bearer {token}"})


def total_listados(c, **params):
    r = c.get("/api/gerid/requerimentos", params=params, headers=LOGIN)
    assert r.status_code == 200, r.text
    return r.json()["total"]


# ---------------------------------------------------------------- testes

def test_lote_completo_cria_registros(cliente):
    r = enviar(cliente, lote([
        req("P-0001", status="Em análise", categoria="analise"),
        req("P-0002", status="Exigência", categoria="exigencia", prazo=dmy(3)),
        req("P-0003", status="Concedido", categoria="concedido"),
    ]))
    assert r.status_code == 200, r.text
    corpo = r.json()
    assert corpo["ok"] is True
    assert (corpo["criados"], corpo["atualizados"], corpo["historico"]) == (3, 0, 0)
    assert total_listados(cliente) == 3


def test_reenvio_do_mesmo_lote_e_idempotente(cliente):
    corpo = lote([req("P-0010", status="Exigência", categoria="exigencia", prazo=dmy(4))])
    enviar(cliente, corpo)
    r = enviar(cliente, corpo)
    assert r.status_code == 200
    assert r.json()["criados"] == 0
    assert r.json()["atualizados"] == 1
    assert r.json()["historico"] == 0
    assert total_listados(cliente) == 1
    detalhe = cliente.get("/api/gerid/requerimentos/P-0010", headers=LOGIN).json()
    assert detalhe["historico"] == []


def test_mudanca_de_status_gera_historico(cliente):
    enviar(cliente, lote([req("P-0020", status="Em análise", categoria="analise")]))
    r = enviar(cliente, lote([req("P-0020", status="Exigência", categoria="exigencia", prazo=dmy(5))]))
    assert r.json()["historico"] == 1

    detalhe = cliente.get("/api/gerid/requerimentos/P-0020", headers=LOGIN).json()
    assert len(detalhe["historico"]) == 1
    assert detalhe["historico"][0]["de"] == "Em análise"
    assert detalhe["historico"][0]["para"] == "Exigência"
    assert detalhe["prazo"] == dmy(5)
    assert detalhe["urgente"] is True

    # reenviar sem mudar nao duplica o historico
    enviar(cliente, lote([req("P-0020", status="Exigência", categoria="exigencia", prazo=dmy(5))]))
    detalhe = cliente.get("/api/gerid/requerimentos/P-0020", headers=LOGIN).json()
    assert len(detalhe["historico"]) == 1


def test_sumido_e_marcado_sem_apagar(cliente):
    enviar(cliente, lote([req("P-0030"), req("P-0031")]))
    # lote completo sem P-0031: ele sumiu do GERID
    r = enviar(cliente, lote([req("P-0030")], completo=True))
    assert r.json()["sumidos"] == 1

    assert total_listados(cliente) == 1                       # some da lista padrao
    assert total_listados(cliente, incluir_sumidos="true") == 2  # mas continua no banco
    sumido = cliente.get("/api/gerid/requerimentos/P-0031", headers=LOGIN).json()
    assert sumido["sumiu_em"] is not None


def test_lista_explicita_de_sumidos_com_lote_parcial(cliente):
    enviar(cliente, lote([req("P-0040"), req("P-0041")]))
    r = enviar(cliente, lote([req("P-0040")], completo=False, sumiram=["P-0041"]))
    assert r.json()["sumidos"] == 1
    assert total_listados(cliente, incluir_sumidos="true") == 2


def test_sumido_volta_a_aparecer(cliente):
    enviar(cliente, lote([req("P-0050"), req("P-0051")]))
    enviar(cliente, lote([req("P-0050")]))
    enviar(cliente, lote([req("P-0050"), req("P-0051")]))
    detalhe = cliente.get("/api/gerid/requerimentos/P-0051", headers=LOGIN).json()
    assert detalhe["sumiu_em"] is None


def test_lote_vazio_nao_apaga_nem_marca_sumido(cliente):
    enviar(cliente, lote([req("P-0060"), req("P-0061")]))
    r = enviar(cliente, lote([], completo=True))
    assert r.status_code == 200
    assert r.json()["ok"] is False
    assert r.json()["sumidos"] == 0
    assert total_listados(cliente, incluir_sumidos="true") == 2
    resumo = cliente.get("/api/gerid/resumo", headers=LOGIN).json()
    assert resumo["sumidos"] == 0
    assert resumo["total_ativos"] == 2
    # a tentativa vazia aparece como ultima leitura, mas nao como ultima OK
    assert resumo["ultima_leitura"]["ok"] is False
    assert resumo["ultima_leitura_ok"]["ok"] is True


def test_token_errado_ou_ausente_retorna_401_e_nao_grava(cliente):
    corpo = lote([req("P-0070")])
    assert enviar(cliente, corpo, token="token-errado").status_code == 401
    assert cliente.post("/api/gerid/sincronizar", json=corpo).status_code == 401
    assert total_listados(cliente) == 0


def test_sem_token_configurado_no_servidor_recusa(cliente, monkeypatch):
    monkeypatch.delenv("GERID_SYNC_TOKEN")
    assert enviar(cliente, lote([req("P-0080")])).status_code == 503


def test_rotas_get_exigem_login_do_sistema(cliente):
    enviar(cliente, lote([req("P-0090")]))
    assert cliente.get("/api/gerid/resumo").status_code == 401
    assert cliente.get("/api/gerid/requerimentos").status_code == 401
    assert cliente.get("/api/gerid/requerimentos/P-0090").status_code == 401
    # o token do robo nao serve para a tela
    assert cliente.get("/api/gerid/resumo", headers=AUTH_ROBO).status_code == 401


def test_filtros_de_lista(cliente):
    enviar(cliente, lote([
        req("P-0100", requerente="MARIA EXEMPLO", categoria="exigencia", status="Exigência", prazo=dmy(2)),
        req("P-0101", requerente="JOAO MODELO", categoria="exigencia", status="Exigência", prazo=dmy(30)),
        req("P-0102", requerente="ANA TESTE", categoria="concedido", status="Concedido"),
    ]))
    assert total_listados(cliente, categoria="exigencia") == 2
    assert total_listados(cliente, busca="joao") == 1
    assert total_listados(cliente, busca="P-0102") == 1
    assert total_listados(cliente, vencendo_em=5) == 1
    assert total_listados(cliente, vencendo_em=60) == 2


def test_resumo_urgentes_e_selo_de_leitura(cliente):
    enviar(cliente, lote([
        req("P-0110", categoria="exigencia", status="Exigência", prazo=dmy(1)),
        req("P-0111", categoria="exigencia", status="Exigência", prazo=dmy(40)),
        req("P-0112", categoria="analise", status="Em análise"),
    ]))
    resumo = cliente.get("/api/gerid/resumo", headers=LOGIN).json()
    assert resumo["por_categoria"]["exigencia"] == 2
    assert resumo["por_categoria"]["analise"] == 1
    assert [u["protocolo"] for u in resumo["urgentes"]] == ["P-0110"]
    assert resumo["atrasada"] is False
    assert resumo["horas_desde_ultima_leitura_ok"] is not None


def test_sem_nenhuma_leitura_aparece_como_atrasada(cliente):
    resumo = cliente.get("/api/gerid/resumo", headers=LOGIN).json()
    assert resumo["ultima_leitura_ok"] is None
    assert resumo["atrasada"] is True
    assert resumo["urgentes"] == []


def test_detalhe_inexistente_retorna_404(cliente):
    assert cliente.get("/api/gerid/requerimentos/NAO-EXISTE", headers=LOGIN).status_code == 404


def test_lote_sem_protocolo_e_recusado(cliente):
    corpo = lote([{"requerente": "SEM PROTOCOLO", "status": "Em análise"}])
    assert enviar(cliente, corpo).status_code == 422
