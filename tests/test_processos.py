"""Testes offline do DataJud (sem rede). Rodar: python -m pytest -q tests/test_processos.py"""
import pytest

from gerid import processos as P

SEQ_SP = "1234567"
ANO = "2026"
NUM_TJSP = P.montar_cnj(SEQ_SP, ANO, "8", "26", "0100")  # TJSP, foro ficticio


def fonte_fake(movs):
    return {
        "numeroProcesso": NUM_TJSP,
        "classe": {"codigo": 1116, "nome": "Procedimento Comum Civel"},
        "assuntos": [{"codigo": 1, "nome": "Auxilio por Incapacidade"}],
        "orgaoJulgador": {"codigo": 99, "nome": "1a Vara Ficticia"},
        "movimentos": movs,
    }


@pytest.fixture
def cache_tmp(tmp_path, monkeypatch):
    arq = tmp_path / "processos.json"
    monkeypatch.setattr(P, "ARQ_CACHE", arq)
    monkeypatch.setenv("DATAJUD_KEY", "CHAVE_FICTICIA")
    monkeypatch.delenv("PROCESSOS_ARQUIVO", raising=False)
    monkeypatch.delenv("SISTEMA_PROCESSOS_URL", raising=False)
    return arq


def test_cnj_digito_verificador():
    assert P.validar_cnj(NUM_TJSP) == NUM_TJSP
    assert P.formatar_cnj(NUM_TJSP) == "1234567-" + NUM_TJSP[7:9] + ".2026.8.26.0100"
    assert P.validar_cnj(P.formatar_cnj(NUM_TJSP)) == NUM_TJSP  # aceita com pontuacao
    dv = int(NUM_TJSP[7:9])
    trocado = NUM_TJSP[:7] + f"{(dv + 1) % 100:02d}" + NUM_TJSP[9:]
    with pytest.raises(ValueError, match="digito verificador"):
        P.validar_cnj(trocado)
    with pytest.raises(ValueError, match="20 digitos"):
        P.validar_cnj("123-45")


def test_alias_por_segmento_e_tribunal():
    assert P.alias_datajud(P.montar_cnj(SEQ_SP, ANO, "4", "01", "0001")) == ("TRF1", "trf1")
    assert P.alias_datajud(P.montar_cnj(SEQ_SP, ANO, "5", "02", "0001")) == ("TRT2", "trt2")
    assert P.alias_datajud(P.montar_cnj(SEQ_SP, ANO, "5", "00", "0001")) == ("TST", "tst")
    assert P.alias_datajud(NUM_TJSP) == ("TJSP", "tjsp")
    assert P.alias_datajud(P.montar_cnj(SEQ_SP, ANO, "3", "00", "0001")) == ("STJ", "stj")
    with pytest.raises(ValueError, match="sem alias"):
        P.alias_datajud(P.montar_cnj(SEQ_SP, ANO, "9", "13", "0001"))  # militar estadual
    with pytest.raises(ValueError, match="sem alias"):
        P.alias_datajud(P.montar_cnj(SEQ_SP, ANO, "8", "99", "0001"))  # UF inexistente


def test_consulta_monta_url_header_e_normaliza(cache_tmp, monkeypatch):
    chamadas = []

    def falso_post(url, corpo, cab):
        chamadas.append((url, corpo, cab))
        movs = [  # fora de ordem de proposito
            {"codigo": 2, "nome": "Conclusos para decisao", "dataHora": "20261205093000"},
            {"codigo": 1, "nome": "Distribuido", "dataHora": "2026-11-20T10:00:00Z"},
            {"codigo": 3, "nome": "Juntada de peticao", "dataHora": "20261210142300"},
        ]
        return {"hits": {"hits": [{"_source": fonte_fake(movs)}]}}

    monkeypatch.setattr(P, "_post_json", falso_post)
    res = P.atualizar(numeros=[NUM_TJSP], pausa=0)

    url, corpo, cab = chamadas[0]
    assert url == "https://api-publica.datajud.cnj.jus.br/api_publica_tjsp/_search"
    assert corpo == {"query": {"match": {"numeroProcesso": NUM_TJSP}}}
    assert cab["Authorization"] == "APIKey CHAVE_FICTICIA"

    p = res["processos"][0]
    assert p["numero"] == P.formatar_cnj(NUM_TJSP)
    assert p["tribunal"] == "TJSP"
    assert p["classe"] == "Procedimento Comum Civel"
    assert p["assuntos"] == ["Auxilio por Incapacidade"]
    assert p["orgao_julgador"] == "1a Vara Ficticia"
    assert p["ultima_movimentacao"] == {"data": "10/12/2026", "nome": "Juntada de peticao"}
    assert res["erro"] is None and res["novidades"] == []


def test_detecta_movimento_novo_so_uma_vez(cache_tmp, monkeypatch):
    movs = [{"codigo": 1, "nome": "Distribuido", "dataHora": "20261120100000"}]

    def post(url, corpo, cab):
        return {"hits": {"hits": [{"_source": fonte_fake(list(movs))}]}}

    monkeypatch.setattr(P, "_post_json", post)

    primeira = P.atualizar(numeros=[NUM_TJSP], pausa=0)
    assert primeira["novidades"] == []  # linha de base: nao inunda o lote
    assert cache_tmp.exists()

    movs.append({"codigo": 2, "nome": "Juntada de peticao", "dataHora": "20261210142300"})
    segunda = P.atualizar(numeros=[NUM_TJSP], pausa=0)
    assert len(segunda["novidades"]) == 1
    novidade = segunda["novidades"][0]
    assert novidade["tribunal"] == "TJSP"
    assert novidade["movimentos"] == [{"data": "10/12/2026", "nome": "Juntada de peticao"}]

    terceira = P.atualizar(numeros=[NUM_TJSP], pausa=0)
    assert terceira["novidades"] == []


def test_erro_de_rede_nao_altera_cache(cache_tmp, monkeypatch):
    def post_ok(url, corpo, cab):
        return {"hits": {"hits": [{"_source": fonte_fake(
            [{"codigo": 1, "nome": "Distribuido", "dataHora": "20261120100000"}])}]}}

    monkeypatch.setattr(P, "_post_json", post_ok)
    P.atualizar(numeros=[NUM_TJSP], pausa=0)  # grava a linha de base
    antes = cache_tmp.read_text(encoding="utf-8")

    def post_falha(url, corpo, cab):
        raise OSError("timeout ficticio")

    monkeypatch.setattr(P, "_post_json", post_falha)
    res = P.atualizar(numeros=[NUM_TJSP], pausa=0)
    assert res["processos"][0]["erro"] == "timeout ficticio"
    assert res["novidades"] == []
    assert cache_tmp.read_text(encoding="utf-8") == antes


def test_pausa_entre_chamadas(cache_tmp, monkeypatch):
    pausas = []
    monkeypatch.setattr(P.time, "sleep", lambda s: pausas.append(s))
    monkeypatch.setattr(P, "_post_json", lambda u, c, h: {"hits": {"hits": []}})
    nums = [P.montar_cnj(f"{i:07d}", ANO, "8", "26", "0100") for i in range(1, 4)]
    res = P.atualizar(numeros=nums, pausa=0.5)
    assert pausas == [0.5, 0.5]
    assert all(p["erro"] == "nao encontrado no DataJud" for p in res["processos"])


def test_sem_chave_nao_consulta(cache_tmp, monkeypatch):
    monkeypatch.delenv("DATAJUD_KEY", raising=False)

    def nao_deve_chamar(*a):
        raise AssertionError("nao deveria consultar sem chave")

    monkeypatch.setattr(P, "_post_json", nao_deve_chamar)
    res = P.atualizar(numeros=[NUM_TJSP], pausa=0)
    assert "DATAJUD_KEY" in res["erro"] and res["processos"] == []


def test_lista_do_arquivo_com_comentario_e_repeticao(cache_tmp, tmp_path, monkeypatch):
    arq = tmp_path / "processos.txt"
    arq.write_text(
        "# processos de teste\n"
        f"{P.formatar_cnj(NUM_TJSP)}  # cliente ficticio A\n"
        "\n"
        f"{NUM_TJSP}\n",
        encoding="utf-8",
    )
    monkeypatch.setenv("PROCESSOS_ARQUIVO", str(arq))
    numeros, avisos = P.lista_processos()
    assert numeros == [P.formatar_cnj(NUM_TJSP)]
    assert avisos == []


def test_arquivo_inexistente_gera_aviso(cache_tmp, tmp_path, monkeypatch):
    monkeypatch.setenv("PROCESSOS_ARQUIVO", str(tmp_path / "nao_existe.txt"))
    numeros, avisos = P.lista_processos()
    assert numeros == [] and "nao encontrado" in avisos[0]


def test_lista_do_sistema_com_falha_vira_aviso(cache_tmp, monkeypatch):
    monkeypatch.setenv("SISTEMA_PROCESSOS_URL", "https://exemplo.invalido/processos")

    def get_falha(url, cab):
        raise OSError("sem rede ficticia")

    monkeypatch.setattr(P, "_get_json", get_falha)
    numeros, avisos = P.lista_processos()
    assert numeros == [] and "sem rede ficticia" in avisos[0]


def test_lista_do_sistema_formato_numero(cache_tmp, monkeypatch):
    monkeypatch.setenv("SISTEMA_PROCESSOS_URL", "https://exemplo.invalido/processos")
    monkeypatch.setenv("SISTEMA_TOKEN", "TOKEN_FICTICIO")
    cabs = []

    def get_ok(url, cab):
        cabs.append(cab)
        return [{"numero": NUM_TJSP}, {"id": 9}]

    monkeypatch.setattr(P, "_get_json", get_ok)
    numeros, _ = P.lista_processos()
    assert numeros == [NUM_TJSP]
    assert cabs[0]["Authorization"] == "Bearer TOKEN_FICTICIO"


def test_data_ordenacao_aceita_os_dois_formatos():
    assert P._data_br("20261210142300") == "10/12/2026"
    assert P._data_br("2026-12-10T14:23:00Z") == "10/12/2026"
    assert P._ordem("2026-12-10T14:23:00Z") == "20261210142300"
    assert P._ordem("20261210") == "20261210000000"
