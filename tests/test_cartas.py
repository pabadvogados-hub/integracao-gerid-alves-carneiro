"""Testes offline do gerid/cartas.py (textos ficticios, sem PDF real). Rodar: python -m pytest -q tests/test_cartas.py"""
import pytest

from gerid import cartas

CONCESSAO = """INSTITUTO NACIONAL DO SEGURO SOCIAL (FICTICIO)
CARTA DE CONCESSÃO DE BENEFÍCIO
Nome: FULANO DE TAL FICTÍCIO
NB: 123.456.789-0
Espécie: 41 - Aposentadoria por Idade
Data de Entrada do Requerimento (DER): 10/03/2026
Data de Início do Benefício (DIB): 10/03/2026
Data de Início do Pagamento (DIP): 01/05/2026
Renda Mensal Inicial (RMI): R$ 1.412,00
Valor mensal do benefício: R$ 1.412,00
Data de Emissão: 15/04/2026
"""

INDEFERIMENTO = """INSTITUTO NACIONAL DO SEGURO SOCIAL (FICTICIO)
COMUNICADO DE DECISÃO - INDEFERIMENTO
NB: 123.456.789-0
Espécie: 87 - Amparo Social à Pessoa com Deficiência
DER: 02/02/2026
Motivo do indeferimento: Renda familiar per capita superior ao limite legal
de 1/4 do salário mínimo.
Data da ciência: 20/02/2026
"""

EXIGENCIA = """INSTITUTO NACIONAL DO SEGURO SOCIAL (FICTICIO)
COMUNICAÇÃO DE EXIGÊNCIA
NB: 123.456.789-0
Espécie: 31 - Auxílio por Incapacidade Temporária
DER: 05/06/2026
Prazo para cumprimento: 30 dias (até 20/12/2026)
Documentos exigidos: laudo médico atualizado; comprovante de residência.
Caso a exigência não seja cumprida no prazo, o requerimento será indeferido.
Data de emissão: 01/12/2026
"""

PERICIA = """INSTITUTO NACIONAL DO SEGURO SOCIAL (FICTICIO)
CARTA DE EXIGÊNCIA - AGENDAMENTO DE PERÍCIA MÉDICA
NB: 123.456.789-0
Espécie: 32 - Aposentadoria por Invalidez
Data: 18/01/2027 Horário: 08h30
Local: Agência da Previdência Social fictícia - Av. Exemplo, 100, Centro
Compareça com documento com foto e exames.
Data de emissão: 10/12/2026
"""

DECISAO = """INSTITUTO NACIONAL DO SEGURO SOCIAL (FICTICIO)
COMUNICADO DE DECISÃO
NB: 123.456.789-0
Espécie: 80 - Salário-Maternidade
Benefício deferido conforme análise documental.
"""


def test_concessao_extrai_campos():
    r = cartas.analisar_texto(CONCESSAO)
    assert r["tipo"] == "concessao"
    assert r["nb"] == "123.456.789-0"
    assert r["especie_codigo"] == "41"
    assert r["especie_nome"] == "Aposentadoria por Idade"
    assert r["der"] == "10/03/2026"
    assert r["dib"] == "10/03/2026"
    assert r["dip"] == "01/05/2026"
    assert r["rmi"] == 1412.0
    assert r["valor"] == 1412.0
    assert r["emissao"] == "15/04/2026"
    assert r["motivo"] is None and r["pericia"] is None


def test_indeferimento_motivo_e_ciencia():
    r = cartas.analisar_texto(INDEFERIMENTO)
    assert r["tipo"] == "indeferimento"
    assert r["especie_codigo"] == "87"
    assert r["der"] == "02/02/2026"
    assert r["ciencia"] == "20/02/2026"
    assert r["motivo"].startswith("Renda familiar per capita")
    assert "1/4 do salário mínimo" in r["motivo"]


def test_exigencia_com_indeferido_no_corpo_continua_exigencia():
    r = cartas.analisar_texto(EXIGENCIA)
    assert r["tipo"] == "exigencia"
    assert r["prazo"] == "20/12/2026"
    assert r["especie_codigo"] == "31"


def test_pericia_data_hora_local():
    r = cartas.analisar_texto(PERICIA)
    assert r["tipo"] == "pericia"
    assert r["pericia"]["tipo"] == "pericia_medica"
    assert r["pericia"]["data"] == "18/01/2027"
    assert r["pericia"]["hora"] == "08:30"
    assert r["pericia"]["local"].startswith("Agência da Previdência")


def test_decisao_deferido():
    assert cartas.analisar_texto(DECISAO)["tipo"] == "decisao"


def test_texto_vazio_e_desconhecido():
    r = cartas.analisar_texto("")
    assert r["tipo"] == "desconhecido"
    assert r["nb"] is None and r["rmi"] is None and r["pericia"] is None


def test_nb_formatacao_sem_pontuacao():
    assert cartas.analisar_texto("NB 1234567890")["nb"] == "123.456.789-0"


def _fake_pdfs(tmp_path, monkeypatch, mapa):
    """Troca a leitura do PDF por textos fixos (mapa: bytes do arquivo -> texto)."""
    chamadas = []

    def falso(dados):
        chamadas.append(dados)
        return mapa[dados]

    monkeypatch.setattr(cartas, "extrair_texto", falso)
    monkeypatch.setattr(cartas, "motor_pdf", lambda: "pypdf")
    monkeypatch.setattr(cartas, "ARQ_CACHE", tmp_path / "cache" / "cartas.json")
    return chamadas


def test_ler_pasta_usa_cache_por_hash(tmp_path, monkeypatch):
    pasta = tmp_path / "PROTOCOLO"
    pasta.mkdir()
    (pasta / "a.pdf").write_bytes(b"AAA")
    (pasta / "b.PDF").write_bytes(b"BBB")
    (pasta / "ignorado.txt").write_bytes(b"CCC")
    chamadas = _fake_pdfs(tmp_path, monkeypatch, {b"AAA": CONCESSAO, b"BBB": INDEFERIMENTO})

    res = cartas.ler_pasta(pasta)
    assert sorted(c["tipo"] for c in res) == ["concessao", "indeferimento"]
    assert len(chamadas) == 2
    assert cartas.ARQ_CACHE.exists()

    res2 = cartas.ler_pasta(pasta)
    assert len(res2) == 2
    assert len(chamadas) == 2  # segunda leitura veio do cache
    assert {c["arquivo"] for c in res2} == {"a.pdf", "b.PDF"}


def test_ler_requerimento_consolida(tmp_path, monkeypatch):
    pasta = tmp_path / "PROTOCOLO"
    pasta.mkdir()
    (pasta / "concessao.pdf").write_bytes(b"AAA")
    (pasta / "indeferimento.pdf").write_bytes(b"BBB")
    _fake_pdfs(tmp_path, monkeypatch, {b"AAA": CONCESSAO, b"BBB": INDEFERIMENTO})

    r = cartas.ler_requerimento({"protocolo": "PROTO-FICTICIO-1", "pasta": str(pasta)})
    assert r["protocolo"] == "PROTO-FICTICIO-1"
    assert r["nb"] == "123.456.789-0"
    assert r["tipo_atual"] == "concessao"  # emissao 15/04/2026 e mais recente que a ciencia de 20/02/2026
    assert r["rmi"] == 1412.0
    assert r["motivo_indeferimento"].startswith("Renda familiar")
    assert r["avisos"] == []


def test_ler_requerimento_avisa_nb_divergente(tmp_path, monkeypatch):
    pasta = tmp_path / "PROTOCOLO"
    pasta.mkdir()
    (pasta / "x.pdf").write_bytes(b"AAA")
    (pasta / "y.pdf").write_bytes(b"BBB")
    outro_nb = INDEFERIMENTO.replace("123.456.789-0", "999.888.777-6")
    _fake_pdfs(tmp_path, monkeypatch, {b"AAA": CONCESSAO, b"BBB": outro_nb})
    r = cartas.ler_requerimento({"protocolo": "P", "pasta": str(pasta)})
    assert any("NB diferente" in a for a in r["avisos"])


def test_sem_leitor_de_pdf_avisa(tmp_path, monkeypatch):
    pasta = tmp_path / "PROTOCOLO"
    pasta.mkdir()
    (pasta / "x.pdf").write_bytes(b"AAA")
    monkeypatch.setattr(cartas, "motor_pdf", lambda: None)
    monkeypatch.setattr(cartas, "ARQ_CACHE", tmp_path / "cache" / "cartas.json")
    res = cartas.ler_pasta(pasta)
    assert len(res) == 1 and "leitor de PDF" in res[0]["erro"]
    assert not cartas.ARQ_CACHE.exists()  # erro de leitor nao entra no cache


def test_pasta_inexistente_devolve_lista_vazia(tmp_path):
    assert cartas.ler_pasta(tmp_path / "nao_existe") == []


def test_pdf_gerado_com_reportlab(tmp_path, monkeypatch):
    """Gera um PDF ficticio com reportlab e le com o leitor real. Pula se reportlab nao estiver instalado."""
    pytest.importorskip("reportlab")
    if cartas.motor_pdf() is None:
        pytest.skip("nenhum leitor de PDF instalado")
    from reportlab.pdfgen import canvas

    arq = tmp_path / "carta.pdf"
    c = canvas.Canvas(str(arq))
    y = 800
    for linha in PERICIA.splitlines():
        c.drawString(40, y, linha[:95])
        y -= 16
    c.save()

    monkeypatch.setattr(cartas, "ARQ_CACHE", tmp_path / "cache" / "cartas.json")
    res = cartas.ler_pasta(tmp_path)
    assert len(res) == 1 and res[0]["erro"] is None
    assert res[0]["tipo"] == "pericia"
    assert res[0]["nb"] == "123.456.789-0"
    assert res[0]["pericia"]["data"] == "18/01/2027"
