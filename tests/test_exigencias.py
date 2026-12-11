"""Testes offline do analista de exigencias (sem INSS, sem IA real). Rodar: python -m pytest -q"""
import json
from types import SimpleNamespace

import anthropic
import pytest

from gerid import config, exigencias
from gerid.modelos import Requerimento

TELAS = config.carregar_telas()

TEXTO_A = ("Comunicação de exigência. Apresentar autodeclaração de segurado especial e certidão de casamento. "
           "Prazo: 30 dias. Sob pena de indeferimento.")
TEXTO_B = ("Exigência: apresentar CNIS atualizado e PPP da empresa Exemplo Ltda. Prazo final para cumprimento: "
           "20/12/2026.")
TEXTO_C = ("Documentos necessários:\n- Comprovante de residência em seu nome\n"
           "- Declaração do grupo familiar (CadÚnico)")
TEXTO_D = "Apresentar procuração ou termo de representação legal."


def req(**kw):
    base = dict(protocolo="1234567890", requerente="Maria Exemplo Silva", cpf="123.456.789-09",
                servico="Aposentadoria por idade", categoria="exigencia")
    base.update(kw)
    return Requerimento(**base)


def test_regras_autodeclaracao_e_certidao():
    a = exigencias.analisar(TEXTO_A, req(prazo="30 dias"))
    assert "Autodeclaração rural" in a["documentos_pedidos"]
    assert "Certidão de casamento ou união estável" in a["documentos_pedidos"]
    assert a["quem_providencia"] == "cliente"
    assert a["prazo_citado"] == "30 dias"
    assert a["fonte"] == "regras"


def test_regras_prazo_final_vira_risco_alto_e_quem_e_cliente_por_ppp():
    b = exigencias.analisar(TEXTO_B, req())
    assert "CNIS" in b["documentos_pedidos"] and "PPP / LTCAT" in b["documentos_pedidos"]
    assert b["prazo_citado"] == "20/12/2026"
    assert b["risco"] == "alto"  # "prazo final" e urgente mesmo com o prazo longe
    assert b["quem_providencia"] == "cliente"


def test_regras_lista_e_grupo_familiar():
    c = exigencias.analisar(TEXTO_C, req())
    assert "Comprovante de residência" in c["documentos_pedidos"]
    assert "Grupo familiar / CadÚnico" in c["documentos_pedidos"]
    assert c["quem_providencia"] == "cliente"


def test_procuracao_fica_com_o_escritorio():
    d = exigencias.analisar(TEXTO_D, req())
    assert d["documentos_pedidos"] == ["Procuração / termo de representação"]
    assert d["quem_providencia"] == "escritório"


def test_texto_vazio_nao_inventa_nada():
    v = exigencias.analisar("", req())
    assert v["documentos_pedidos"] == [] and v["mensagem_cliente"] == "" and v["risco"] == "medio"


def test_mensagem_cordial_sem_promessa():
    for texto in (TEXTO_A, TEXTO_B, TEXTO_C, TEXTO_D):
        msg = exigencias.analisar(texto, req())["mensagem_cliente"].lower()
        assert "garant" not in msg and "aprovad" not in msg


def test_recortar_pega_janela_das_palavras_chave():
    cfg = exigencias._cfg(TELAS)
    pagina = "Menu\nInicio\nComunicação de exigência\nApresentar CTPS\nPrazo 30 dias\nRodape"
    trecho = exigencias._recortar(pagina, cfg)
    assert "Apresentar CTPS" in trecho and "Prazo 30 dias" in trecho
    assert "Inicio" in trecho  # uma linha antes da palavra-chave
    assert "Menu" not in trecho  # fora da janela (2 linhas antes da palavra-chave)
    assert exigencias._recortar("nada relevante aqui", cfg) == ""


def test_ia_nao_recebe_cpf_nome_nem_protocolo(monkeypatch):
    chamadas = []
    resposta = {"resumo": "Pede CNIS e PPP.", "documentos_pedidos": ["CNIS", "PPP"], "quem_providencia": "cliente",
                "prazo_citado": "", "risco": "baixo", "mensagem_cliente": "Olá! Precisamos do CNIS.",
                "observacoes": "ok"}

    class Fake:
        def __init__(self, *a, **kw):
            self.messages = self

        def create(self, **kw):
            chamadas.append(kw)
            return SimpleNamespace(content=[SimpleNamespace(type="text", text=json.dumps(resposta))])

    monkeypatch.setenv("ANTHROPIC_API_KEY", "chave-falsa")
    monkeypatch.delenv("EXIGENCIA_MODELO", raising=False)
    monkeypatch.setattr(anthropic, "Anthropic", Fake)
    texto = TEXTO_B + "\nMaria Exemplo Silva, CPF 123.456.789-09, protocolo 1234567890."
    r = req()
    a = exigencias.analisar(texto, r)

    assert len(chamadas) == 1
    prompt = json.dumps(chamadas[0], ensure_ascii=False)
    for proibido in ("123.456.789-09", "12345678909", "Maria", "Exemplo Silva", "1234567890"):
        assert proibido not in prompt
    assert chamadas[0]["model"] == "claude-sonnet-5-5"
    assert a["fonte"] == "ia" and a["resumo"] == "Pede CNIS e PPP."
    assert a["risco"] == "alto"  # IA nao rebaixa risco de prazo urgente


def test_modelo_pode_vir_do_env(monkeypatch):
    usados = []

    class Fake:
        def __init__(self, *a, **kw):
            self.messages = self

        def create(self, **kw):
            usados.append(kw["model"])
            return SimpleNamespace(content=[SimpleNamespace(type="text", text="{}")])

    monkeypatch.setenv("ANTHROPIC_API_KEY", "x")
    monkeypatch.setenv("EXIGENCIA_MODELO", "modelo-de-teste")
    monkeypatch.setattr(anthropic, "Anthropic", Fake)
    exigencias.analisar(TEXTO_A, req())
    assert usados == ["modelo-de-teste"]


@pytest.mark.parametrize("resposta", ["isso nao e json", "[1, 2]", ""])
def test_falha_da_ia_volta_para_regras(monkeypatch, resposta):
    class Fake:
        def __init__(self, *a, **kw):
            self.messages = self

        def create(self, **kw):
            return SimpleNamespace(content=[SimpleNamespace(type="text", text=resposta)])

    monkeypatch.setenv("ANTHROPIC_API_KEY", "x")
    monkeypatch.setattr(anthropic, "Anthropic", Fake)
    a = exigencias.analisar(TEXTO_A, req())
    assert a["fonte"] == "regras" and "Autodeclaração rural" in a["documentos_pedidos"]


def test_excecao_da_ia_volta_para_regras(monkeypatch):
    class Fake:
        def __init__(self, *a, **kw):
            self.messages = self

        def create(self, **kw):
            raise RuntimeError("sem rede")

    monkeypatch.setenv("ANTHROPIC_API_KEY", "x")
    monkeypatch.setattr(anthropic, "Anthropic", Fake)
    a = exigencias.analisar(TEXTO_D, req())
    assert a["fonte"] == "regras" and "IA não usada" in a["observacoes"]


def test_sem_chave_nao_chama_ia(monkeypatch):
    monkeypatch.delenv("ANTHROPIC_API_KEY", raising=False)

    def proibido(*a, **kw):
        raise AssertionError("IA nao deveria ser chamada")

    monkeypatch.setattr(anthropic, "Anthropic", proibido)
    assert exigencias.analisar(TEXTO_A, req())["fonte"] == "regras"


def test_salvar_pacote_grava_so_o_rascunho(tmp_path):
    r = req(prazo_calculado="20/12/2026")
    a = exigencias.analisar(TEXTO_B, r)
    arq = exigencias.salvar_pacote(r, a, tmp_path / "CLIENTE")
    assert arq.name == "ANALISE_EXIGENCIA.md" and arq.exists()
    conteudo = arq.read_text(encoding="utf-8")
    assert "RASCUNHO PARA REVISÃO HUMANA" in conteudo and "CNIS" in conteudo


def test_processar_usa_cache_e_ignora_nao_exigencia(monkeypatch, tmp_path):
    monkeypatch.setattr(exigencias, "ARQ_CACHE", tmp_path / "exigencias.json")
    monkeypatch.delenv("ANTHROPIC_API_KEY", raising=False)
    lidos, analisados = [], []

    def ler(pagina, r, telas):
        lidos.append(r.protocolo)
        return TEXTO_A

    original = exigencias.analisar

    def contar(texto, r):
        analisados.append(r.protocolo)
        return original(texto, r)

    monkeypatch.setattr(exigencias, "ler_texto_exigencia", ler)
    monkeypatch.setattr(exigencias, "analisar", contar)
    reqs = [req(protocolo="1", categoria="exigencia"), req(protocolo="2", categoria="concedido")]

    primeira = exigencias.processar(None, reqs, TELAS)
    assert set(primeira) == {"1"} and lidos == ["1"] and analisados == ["1"]
    assert (tmp_path / "exigencias.json").exists()

    segunda = exigencias.processar(None, reqs, TELAS)
    assert segunda == primeira and analisados == ["1"]  # texto igual: nao reanalisa

    monkeypatch.setattr(exigencias, "ler_texto_exigencia", lambda p, r, t: TEXTO_D)
    exigencias.processar(None, reqs, TELAS)
    assert analisados == ["1", "1"]  # texto mudou: reanalisa
