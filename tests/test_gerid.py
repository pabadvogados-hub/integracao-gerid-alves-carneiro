"""Testes offline (sem INSS). Rodar: python -m pytest -q"""
import json
from datetime import date

import pytest

from gerid import config, estado, resumo, sincronizar
from gerid.extrator import JS_TABELAS, escolher_tabela, linhas_para_brutos
from gerid.mascara import mascarar_texto, mascarar_url
from gerid.modelos import classificar_status, ler_data, mapear_colunas, normalizar
from gerid.navegador import _permitido, texto_proibido

TELAS = config.carregar_telas()


def req(**kw):
    return normalizar(kw, TELAS, 30)


def test_status():
    s = TELAS["status"]
    assert classificar_status("Exigência", s) == "exigencia"
    assert classificar_status("PENDENTE DE CUMPRIMENTO DE EXIGENCIA", s) == "exigencia"
    assert classificar_status("Concluída - Indeferida", s) == "indeferido"
    assert classificar_status("Concluída - Deferida", s) == "concedido"
    assert classificar_status("Em análise", s) == "analise"
    assert classificar_status("Cancelada", s) == "cancelado"


def test_datas():
    assert ler_data("10/12/2026 14:00") == date(2026, 12, 10)
    assert ler_data("2026-12-10T10:00:00") == date(2026, 12, 10)
    assert ler_data("31/02/2026") is None


def test_prazo_da_tela_e_estimado():
    r = req(protocolo="1", status="Exigência", prazo="20/12/2026")
    assert r.prazo_calculado == "20/12/2026" and not r.prazo_estimado
    r = req(protocolo="2", status="Exigência", ultima_atualizacao="01/12/2026")
    assert r.prazo_calculado == "31/12/2026" and r.prazo_estimado
    assert r.dias_restantes(date(2026, 12, 28)) == 3
    assert req(protocolo="", status="x") is None


def test_colunas():
    mapa = mapear_colunas(["Nº do Requerimento", "Serviço", "Requerente", "Situação", "Data de Entrada"], TELAS["colunas"])
    assert set(mapa.values()) == {"protocolo", "servico", "requerente", "status", "data_entrada"}


def test_mascara():
    assert "<cpf>" in mascarar_texto("CPF 123.456.789-00")
    assert "123456789" not in mascarar_texto("NB 1234567890")
    assert mascarar_url("https://x.gov.br/api/tarefas/123456/docs?cpf=1") == "https://x.gov.br/api/tarefas/{id}/docs?cpf=…"


def test_trava():
    assert texto_proibido("Cumprir Exigência", TELAS)
    assert texto_proibido("  ENVIAR  ", TELAS)
    assert not texto_proibido("Baixar comprovante", TELAS)
    assert _permitido("GET", "https://a/b", [])
    assert not _permitido("POST", "https://atendimento.inss.gov.br/api/exigencia", [])
    assert _permitido("POST", "https://atendimento.inss.gov.br/api/tarefas/pesquisa", ["/tarefas/pesquisa"])


def test_estado_resumo_lote(tmp_path, monkeypatch):
    monkeypatch.setattr(config, "PASTA_SAIDA", tmp_path)
    monkeypatch.delenv("SISTEMA_URL", raising=False)
    db = tmp_path / "t.db"
    d1 = [req(protocolo="1", requerente="A", status="Em análise"), req(protocolo="2", requerente="B", status="Em análise")]
    m = estado.comparar_e_salvar(d1, db)
    assert m["primeira_vez"] and not m["novos"]
    d2 = [req(protocolo="1", requerente="A", status="Exigência", ultima_atualizacao=date.today().strftime("%d/%m/%Y")),
          req(protocolo="3", requerente="C", status="Em análise")]
    m = estado.comparar_e_salvar(d2, db)
    assert [r.protocolo for r, _ in m["mudaram"]] == ["1"]
    assert [r.protocolo for r in m["novos"]] == ["3"] and m["sumiram"] == ["2"]
    texto = resumo.montar(d2, m)
    assert "Mudaram de status" in texto and "Exigencias em aberto" in texto
    lote = sincronizar.montar_lote(d2, m, {"1": ["carta.pdf"]})
    assert lote["mudancas"] == [{"protocolo": "1", "de": "Em análise", "para": "Exigência"}]
    assert lote["requerimentos"][0]["documentos"] == ["carta.pdf"]
    msg = sincronizar.enviar(lote)
    assert "gravado" in msg
    assert json.loads(next(tmp_path.glob("lote_*.json")).read_text(encoding="utf-8"))["novos"] == ["3"]


HTML = """
<table id="menu"><tr><th>Atalho</th></tr><tr><td>x</td></tr></table>
<table id="lista"><thead><tr><th>Protocolo</th><th>Serviço</th><th>Requerente</th><th>Status</th><th>Prazo</th><th></th></tr></thead>
<tbody>{linhas}</tbody></table>
<button id="prox" aria-label="Próxima página" onclick="window.pg++; render()">›</button>
<button id="cumprir" onclick="window.protocolou = true">Cumprir Exigência</button>
<script>
window.pg = 0;
const dados = [[["111","BPC","ANA","Exigência","20/12/2026"],["222","Salário-Maternidade","BIA","Em análise",""]],
               [["333","Aposentadoria","CAIO","Concluída - Indeferida",""]]];
function render(){
  const ls = dados[window.pg] || [];
  document.querySelector('#lista tbody').innerHTML = ls.map(l => '<tr>' + l.map(c => '<td>'+c+'</td>').join('')
     + '<td><a href="https://exemplo/req/'+l[0]+'">ver</a></td></tr>').join('');
  document.getElementById('prox').disabled = window.pg >= dados.length - 1;
}
render();
</script>
"""


@pytest.fixture(scope="module")
def pagina():
    from playwright.sync_api import sync_playwright
    with sync_playwright() as p:
        nav = p.chromium.launch()
        pg = nav.new_page()
        pg.set_content(HTML.replace("{linhas}", ""))
        yield pg
        nav.close()


def test_le_tabela_com_paginacao(pagina):
    from gerid.extrator import _proxima_pagina
    todos = []
    while True:
        esc = escolher_tabela(pagina.evaluate(JS_TABELAS, None), TELAS["colunas"])
        todos += linhas_para_brutos(*esc)
        if not _proxima_pagina(pagina, TELAS):
            break
    assert [b["protocolo"] for b in todos] == ["111", "222", "333"]
    assert todos[0]["link_detalhe"].endswith("/req/111")
    reqs = [normalizar(b, TELAS, 30) for b in todos]
    assert [r.categoria for r in reqs] == ["exigencia", "analise", "indeferido"]


def test_trava_recusa_clique_de_protocolo(pagina):
    from gerid.navegador import AcaoProibida, clicar_seguro
    with pytest.raises(AcaoProibida):
        clicar_seguro(pagina.locator("#cumprir"), TELAS)
    assert pagina.evaluate("window.protocolou === undefined")


def test_janela_pin_e_escape():
    from gerid.certificado import _escapar, eh_janela_de_pin
    assert eh_janela_de_pin("Token Logon")
    assert eh_janela_de_pin("SafeNet Authentication Client")
    assert eh_janela_de_pin("Segurança do Windows")
    assert eh_janela_de_pin("Digite o PIN")
    assert not eh_janela_de_pin("Documento - Bloco de Notas")
    assert not eh_janela_de_pin("")
    assert _escapar("12+3(4)") == "12{+}3{(}4{)}"


def test_login_trava_libera_fluxo_govbr():
    assert _permitido("POST", "https://certificado.sso.acesso.gov.br/login", [])
    assert _permitido("POST", "https://atendimento.inss.gov.br/api/auth/callback", [])
