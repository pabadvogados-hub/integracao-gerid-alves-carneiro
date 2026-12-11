"""Testes offline dos rascunhos ao cliente (nada e enviado). Rodar: python -m pytest -q"""
import json
import re
from datetime import date, timedelta

import pytest

from gerid import config, mensagens_cliente as mc
from gerid.modelos import normalizar

TELAS = config.carregar_telas()
HOJE = date(2026, 12, 11)
CPF = "123.456.789-09"


@pytest.fixture(autouse=True)
def ambiente(tmp_path, monkeypatch):
    monkeypatch.delenv("ESCRITORIO_ASSINATURA", raising=False)
    monkeypatch.setattr(config, "PASTA_SAIDA", tmp_path / "saida")
    return tmp_path


def req(status, requerente="MARIA APARECIDA SILVA", data_entrada="01/09/2026", servico="Aposentadoria por idade",
        protocolo="1234567890", cpf=CPF, unidade="", **extras):
    bruto = {"protocolo": protocolo, "status": status, "requerente": requerente, "cpf": cpf,
             "servico": servico, "data_entrada": data_entrada, "unidade": unidade, **extras}
    return normalizar(bruto, TELAS, 30)


def mudancas(novos=(), mudaram=()):
    return {"novos": list(novos), "mudaram": list(mudaram), "sumiram": [], "primeira_vez": False}


def unico(r, novo=False, hoje=HOJE):
    lista = mc.gerar(mudancas(novos=[r]) if novo else mudancas(mudaram=[(r, "Em análise")]), hoje=hoje)
    assert len(lista) == 1, lista
    return lista[0]


def test_protocolado_quando_novo_em_analise():
    recente = (HOJE - timedelta(days=5)).strftime("%d/%m/%Y")
    item = unico(req("Em análise", data_entrada=recente), novo=True)
    assert item["evento"] == "protocolado"
    assert "protocolo 1234567890" in item["texto"]
    assert "Oi, Maria!" in item["texto"]
    assert "de aposentadoria por idade" in item["texto"]


def test_concedido_parabens_sem_prometer_valor():
    item = unico(req("Concluída - Deferida"))
    assert item["evento"] == "concedido"
    texto = item["texto"]
    assert "Parabéns" in texto
    assert "primeiro pagamento" in texto
    assert "R$" not in texto


def test_indeferido_acolhedor_sem_juridiques():
    item = unico(req("Indeferido"))
    assert item["evento"] == "indeferido"
    texto = item["texto"]
    assert "Dra. Fabiana" in texto
    assert "melhor caminho" in texto
    for termo in ("indeferimento", "mandado", "impugn", "ex vi", "tutela"):
        assert termo not in texto.lower()


def test_cancelado():
    item = unico(req("Cancelado"))
    assert item["evento"] == "cancelado"
    assert "cancelado" in item["texto"]


def test_analise_longa_tranquiliza_com_dias():
    antigo = (HOJE - timedelta(days=200)).strftime("%d/%m/%Y")
    item = unico(req("Em análise", data_entrada=antigo))
    assert item["evento"] == "analise_longa"
    assert "200 dias" in item["texto"]
    assert "não precisa fazer nada" in item["texto"]


def test_analise_recente_nao_gera_mensagem_quando_muda():
    recente = (HOJE - timedelta(days=10)).strftime("%d/%m/%Y")
    assert mc.gerar(mudancas(mudaram=[(req("Em análise", data_entrada=recente), "Aguardando")]), hoje=HOJE) == []


def test_pericia_com_data_local_e_hora_dos_extras():
    r = req("Perícia agendada", unidade="APS SAO BERNARDO", data_pericia="15/01/2027",
            hora_pericia="09:30")
    item = unico(r)
    assert item["evento"] == "pericia"
    texto = item["texto"]
    assert "15/01/2027" in texto
    assert "09:30" in texto
    assert "APS SAO BERNARDO" in texto


def test_pericia_sem_data_usa_template_sem_data():
    item = unico(req("Perícia agendada"))
    assert item["evento"] == "pericia"
    assert "entrou na etapa de perícia" in item["texto"]
    assert "15/01" not in item["texto"]


def test_pericia_realizada_nao_vira_agendamento():
    item_lista = mc.gerar(mudancas(mudaram=[(req("Perícia realizada"), "Perícia agendada")]), hoje=HOJE)
    assert item_lista == []


def test_exigencia_fica_fora_deste_modulo():
    r = req("Exigência", prazo="30/12/2026")
    assert r.categoria == "exigencia"
    assert mc.gerar(mudancas(novos=[r]), hoje=HOJE) == []
    assert mc.gerar(mudancas(mudaram=[(r, "Em análise")]), hoje=HOJE) == []


def test_sumiram_nao_gera_nada():
    lista = mc.gerar({"novos": [], "mudaram": [], "sumiram": ["1234567890"]}, hoje=HOJE)
    assert lista == []


def test_nome_vazio_saudacao_neutra():
    item = unico(req("Indeferido", requerente=""))
    assert item["texto"].startswith("Oi! ")


def test_assinatura_padrao_e_configuravel(monkeypatch):
    assert mc.gerar(mudancas(mudaram=[(req("Cancelado"), "Em análise")]), hoje=HOJE)[0]["texto"].endswith(
        "Equipe Alves Carneiro Advocacia")
    monkeypatch.setenv("ESCRITORIO_ASSINATURA", "Dra. Fabiana - Alves Carneiro")
    texto = mc.gerar(mudancas(mudaram=[(req("Cancelado"), "Em análise")]), hoje=HOJE)[0]["texto"]
    assert texto.endswith("Dra. Fabiana - Alves Carneiro")


def test_sem_cpf_e_sem_emoji_em_todos_os_textos():
    emoji = re.compile("[\U0001F300-\U0001FAFF☀-➿⭐✅]")
    cpf_digitos = re.sub(r"\D", "", CPF)
    casos = [
        mudancas(novos=[req("Em análise")]),
        mudancas(mudaram=[(req("Concluída - Deferida"), "Em análise")]),
        mudancas(mudaram=[(req("Indeferido"), "Em análise")]),
        mudancas(mudaram=[(req("Cancelado"), "Em análise")]),
        mudancas(mudaram=[(req("Perícia agendada", data_pericia="15/01/2027"), "Em análise")]),
        mudancas(mudaram=[(req("Perícia agendada"), "Em análise")]),
    ]
    for m in casos:
        for item in mc.gerar(m, hoje=HOJE):
            assert CPF not in item["texto"]
            assert cpf_digitos not in item["texto"]
            assert not emoji.search(item["texto"])
            assert "{" not in item["texto"] and "}" not in item["texto"]


def test_modelos_json_tem_todos_os_eventos():
    modelos = json.loads(mc.ARQ_MODELOS.read_text(encoding="utf-8"))
    esperados = {"protocolado", "analise_longa", "pericia_com_data", "pericia_sem_data",
                 "concedido", "indeferido", "cancelado"}
    assert esperados <= set(modelos["eventos"])


def test_salvar_grava_md_agrupado_e_json_sem_envio(tmp_path):
    lista = mc.gerar(mudancas(
        novos=[req("Em análise", protocolo="1111111111", requerente="JOSE SOUZA")],
        mudaram=[(req("Indeferido", protocolo="2222222222", requerente="JOSE SOUZA"), "Em análise"),
                 (req("Cancelado", protocolo="3333333333", requerente="ANA LIMA"), "Em análise")],
    ), hoje=HOJE)
    caminho = mc.salvar(lista, hoje=HOJE)
    assert caminho.name == "rascunhos_2026-12-11.md"
    assert caminho.parent == config.PASTA_SAIDA
    md = caminho.read_text(encoding="utf-8")
    assert "Nada foi enviado" in md
    assert md.count("## JOSE SOUZA") == 1
    assert "## ANA LIMA" in md
    assert "protocolo 2222222222" in md
    assert CPF not in md
    dados = json.loads((caminho.parent / "rascunhos_2026-12-11.json").read_text(encoding="utf-8"))
    assert len(dados) == 3
    assert all(d["enviado"] is False and d["aprovado"] is False for d in dados)
    assert {"protocolo", "evento", "texto"} <= set(dados[0])


def test_salvar_lista_vazia_avisa_sem_erro(tmp_path):
    caminho = mc.salvar([], hoje=HOJE)
    assert "Nenhuma mudança" in caminho.read_text(encoding="utf-8")
    assert json.loads((caminho.parent / "rascunhos_2026-12-11.json").read_text(encoding="utf-8")) == []
