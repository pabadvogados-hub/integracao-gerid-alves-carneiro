"""Testes do relatorio gerencial com banco temporario FICTICIO. Rodar: python -m pytest -q tests/test_relatorio.py"""
import json
from datetime import date, datetime

import pytest

from gerid import estado, relatorio

AGORA_MES = datetime(2026, 12, 31, 12, 0)   # fim de dezembro: posicao do relatorio mensal
AGORA_SEMANA = datetime(2026, 12, 11, 18, 0)


def _inserir(con, protocolo, servico, categoria, entrada, visto, prazo="", historico=()):
    dados = {"protocolo": protocolo, "servico": servico, "data_entrada": entrada, "prazo": prazo,
             "status": categoria}
    con.execute("INSERT INTO requerimentos (protocolo, dados, categoria, status, visto_primeiro, visto_ultimo) VALUES (?,?,?,?,?,?)",
                (protocolo, json.dumps(dados, ensure_ascii=False), categoria, categoria, visto, visto))
    for quando, de, para in historico:
        con.execute("INSERT INTO historico VALUES (?,?,?,?)", (quando, protocolo, de, para))


@pytest.fixture
def banco(tmp_path):
    caminho = tmp_path / "dados" / "gerid.db"
    con = estado._conectar(caminho)
    rural = "Aposentadoria por idade rural"
    # P1: decidido (concedido) em 05/12, entrada 20/11 -> 15 dias
    _inserir(con, "P-0001", rural, "concedido", "20/11/2026 09:00", "2026-11-21T08:00:00",
             historico=[("2026-12-05T10:00:00", "Em análise", "Concluída - Deferida")])
    # P2: indeferido em 10/12, entrada 01/10 -> 70 dias
    _inserir(con, "P-0002", "BPC/LOAS", "indeferido", "01/10/2026", "2026-10-02T08:00:00",
             historico=[("2026-12-10T09:00:00", "Em análise", "Concluída - Indeferida")])
    # P3: novo, ja em exigencia na primeira leitura (04/12), prazo 20/12 -> vencida em aberto
    _inserir(con, "P-0003", "Salário-maternidade", "exigencia", "03/12/2026", "2026-12-04T08:00:00",
             prazo="20/12/2026")
    # P4: novo, exigencia em 08/12 (prazo 30/12), cumprida em 15/12 -> no prazo
    _inserir(con, "P-0004", rural, "analise", "01/12/2026", "2026-12-02T08:00:00", prazo="30/12/2026",
             historico=[("2026-12-08T09:00:00", "Em análise", "Exigência"),
                        ("2026-12-15T09:00:00", "Exigência", "Em análise")])
    # P5: parado desde a primeira leitura (02/08) -> 151 dias
    _inserir(con, "P-0005", "Auxílio por incapacidade", "analise", "01/08/2026", "2026-08-02T08:00:00")
    # P6: parado desde 05/11 -> 56 dias
    _inserir(con, "P-0006", "BPC/LOAS", "analise", "01/11/2026", "2026-11-05T08:00:00")
    # P7: decidido em novembro (fora de dezembro)
    _inserir(con, "P-0007", rural, "concedido", "20/10/2026", "2026-10-21T08:00:00",
             historico=[("2026-11-15T09:00:00", "Em análise", "Concluída - Deferida")])
    # P8: novo em 15/12, cancelado (nao conta como decidido nem parado)
    _inserir(con, "P-0008", "BPC/LOAS", "cancelado", "15/12/2026", "2026-12-16T08:00:00")
    # P10: novo em 01/12, exigencia 02/12 com prazo 10/12, cumprida em 20/12 -> fora do prazo
    _inserir(con, "P-0010", rural, "analise", "01/12/2026", "2026-12-01T08:00:00", prazo="10/12/2026",
             historico=[("2026-12-02T09:00:00", "Em análise", "Exigência"),
                        ("2026-12-20T09:00:00", "Exigência", "Em análise")])
    con.commit()
    con.close()
    return caminho


def test_mes_resumo(banco, tmp_path):
    r = relatorio.gerar_mes(2026, 12, caminho_db=banco, pasta_saida=tmp_path / "saida", agora=AGORA_MES)
    res = r["resumo"]
    assert res["novos_total"] == 4                      # P3, P4, P8, P10
    assert res["decididos"] == 2                        # P1, P2
    assert res["concedidos"] == 1 and res["indeferidos"] == 1
    assert res["taxa_concessao"] == pytest.approx(0.5)
    assert res["tempo_media"] == pytest.approx(42.5)    # (15 + 70) / 2
    assert res["tempo_n"] == 2
    assert res["parados_45"] == 2                       # P5 (151 dias) e P6 (56 dias)
    assert res["parados_90"] == 1                       # P5


def test_mes_exigencias(banco, tmp_path):
    r = relatorio.gerar_mes(2026, 12, caminho_db=banco, pasta_saida=tmp_path / "saida", agora=AGORA_MES)
    texto = r["md"].read_text(encoding="utf-8")
    assert "| P-0003 |" in texto and "vencida_em_aberto" in texto
    assert "| P-0004 |" in texto and "cumprida_no_prazo" in texto
    assert "| P-0010 |" in texto and "cumprida_fora_do_prazo" in texto


def test_mes_arquivos_e_ranking(banco, tmp_path):
    r = relatorio.gerar_mes(2026, 12, caminho_db=banco, pasta_saida=tmp_path / "saida", agora=AGORA_MES)
    assert r["md"].name == "relatorio_2026-12.md" and r["csv"].name == "relatorio_2026-12.csv"
    assert r["resumo"]["servicos"][0]["servico"] == "Aposentadoria por idade rural"
    assert r["resumo"]["servicos"][0]["novos"] == 2
    texto = r["md"].read_text(encoding="utf-8")
    assert "Dezembro/2026" in texto
    assert "Sugestao apenas" in texto                  # aviso de sugestao no bloco de parados
    assert "CPF" in texto                               # so na nota de LGPD, sem valores


def test_csv_sem_dados_pessoais(banco, tmp_path):
    r = relatorio.gerar_mes(2026, 12, caminho_db=banco, pasta_saida=tmp_path / "saida", agora=AGORA_MES)
    linhas = r["csv"].read_text(encoding="utf-8-sig").splitlines()
    assert linhas[0] == ";".join(relatorio.CAMPOS_CSV)
    assert any(l.startswith("decidido;P-0001;") for l in linhas)
    assert any(l.startswith("parado;P-0005;") for l in linhas)
    assert all("cpf" not in l.lower() and "requerente" not in l.lower() for l in linhas)


def test_semana_so_considera_a_janela(banco, tmp_path):
    r = relatorio.gerar_semana(date(2026, 12, 11), caminho_db=banco, pasta_saida=tmp_path / "saida",
                               agora=AGORA_SEMANA)
    res = r["resumo"]
    assert r["md"].name == "relatorio_semana_2026-12-11.md"
    assert res["novos_total"] == 0                      # nenhuma entrada entre 05/12 e 11/12
    assert res["decididos"] == 2                        # P1 em 05/12 (inicio da janela) e P2 em 10/12
    assert res["parados_45"] == 1                       # so P5 (131 dias); P6 tem 36
    texto = r["md"].read_text(encoding="utf-8")
    # snapshot: a exigencia de P4 ainda estava aberta em 11/12 (a cumprida veio em 15/12)
    assert "| P-0004 |" in texto and "| em_aberto |" in texto


def test_banco_inexistente_nao_cria_arquivo(tmp_path):
    caminho = tmp_path / "nao_existe" / "gerid.db"
    r = relatorio.gerar_mes(2026, 12, caminho_db=caminho, pasta_saida=tmp_path / "saida", agora=AGORA_MES)
    assert not caminho.exists()
    assert r["resumo"]["novos_total"] == 0
    assert "Banco local nao encontrado" in r["md"].read_text(encoding="utf-8")


def test_mes_bissexto_fecha_no_dia_29(tmp_path):
    r = relatorio.gerar_mes(2028, 2, caminho_db=tmp_path / "x.db", pasta_saida=tmp_path / "saida",
                            agora=datetime(2028, 3, 1))
    assert "Periodo: 01/02/2028 a 29/02/2028" in r["md"].read_text(encoding="utf-8")
