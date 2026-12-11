"""Testes offline da minuta de recurso (sem INSS). Rodar: python -m pytest -q"""
import re
from pathlib import Path
from datetime import date

import pytest

from gerid import config, recursos
from gerid.modelos import Requerimento


@pytest.fixture
def pasta_clientes(tmp_path, monkeypatch):
    monkeypatch.setattr(config, "PASTA_CLIENTES", str(tmp_path / "CLIENTES"))
    monkeypatch.delenv("PRAZO_RECURSO_DIAS", raising=False)
    return tmp_path / "CLIENTES"


def req(**kw):
    base = dict(protocolo="1234567890", requerente="Cliente Exemplo", servico="Aposentadoria por Idade Rural",
                status="Concluída - Indeferida", categoria="indeferido")
    base.update(kw)
    return Requerimento(**base)


def test_prazo_com_data_de_ciencia_nao_e_estimado(pasta_clientes):
    r = req(extras={"data_ciencia": "01/12/2026", "ultima_atualizacao": "20/11/2026"})
    prazo, estimado, base = recursos.calcular_prazo(r, date(2026, 12, 11))
    assert prazo == date(2026, 12, 31) and estimado is False and base == date(2026, 12, 1)


def test_prazo_sem_ciencia_usa_ultima_atualizacao_e_marca_estimado(pasta_clientes):
    r = req(ultima_atualizacao="01/12/2026")
    prazo, estimado, _ = recursos.calcular_prazo(r, date(2026, 12, 11))
    assert prazo == date(2026, 12, 31) and estimado is True


def test_prazo_configuravel_por_env(pasta_clientes, monkeypatch):
    monkeypatch.setenv("PRAZO_RECURSO_DIAS", "15")
    prazo, _, _ = recursos.calcular_prazo(req(ultima_atualizacao="01/12/2026"))
    assert prazo == date(2026, 12, 16)
    monkeypatch.setenv("PRAZO_RECURSO_DIAS", "xyz")
    assert recursos._dias_recurso() == 30


def test_sem_nenhuma_data_nao_inventa_prazo(pasta_clientes):
    prazo, estimado, base = recursos.calcular_prazo(req(), date(2026, 12, 11))
    assert prazo is None and estimado is True and base is None


def test_preparar_so_indeferidos_e_cria_minuta(pasta_clientes):
    reqs = [
        req(protocolo="111", ultima_atualizacao="01/12/2026", requerente="Maria Exemplo",
            extras={"motivo_indeferimento": "Falta de prova de atividade rural"}),
        req(protocolo="222", categoria="concedido", ultima_atualizacao="01/12/2026"),
        req(protocolo="333", categoria="exigencia", ultima_atualizacao="01/12/2026"),
    ]
    saida = recursos.preparar(reqs, date(2026, 12, 11))
    assert [s["protocolo"] for s in saida] == ["111"]
    s = saida[0]
    assert s["prazo_recurso"] == "31/12/2026" and s["estimado"] is True
    arq = Path(s["arquivo"])
    assert arq.name == "MINUTA_RECURSO.md" and arq.exists()
    texto = arq.read_text(encoding="utf-8")
    assert "MINUTA – REVISÃO OBRIGATÓRIA" in texto
    assert "Falta de prova de atividade rural" in texto
    assert "JUNTA DE RECURSOS" in texto and "CRPS" in texto
    assert "{{NOME}}" in texto and "{{CPF}}" in texto
    assert "art. 305 do Decreto 3.048/99" in texto and "[CONFERIR" in texto
    assert "Novo requerimento" in texto and "Ação judicial" in texto


def test_nao_sobrescreve_minuta_existente(pasta_clientes):
    r = req(protocolo="444", ultima_atualizacao="01/12/2026")
    pasta = recursos.documentos.pasta_do_cliente(r)
    pasta.mkdir(parents=True)
    editada = pasta / "MINUTA_RECURSO.md"
    editada.write_text("texto editado pela advogada", encoding="utf-8")
    saida = recursos.preparar([r], date(2026, 12, 11))
    assert saida[0]["arquivo"] == str(editada)
    assert editada.read_text(encoding="utf-8") == "texto editado pela advogada"


def test_prazo_vencido_aparece_em_destaque(pasta_clientes):
    recursos.preparar([req(protocolo="555", ultima_atualizacao="01/10/2026")], date(2026, 12, 11))
    texto = recursos.documentos.pasta_do_cliente(req(protocolo="555")).joinpath("MINUTA_RECURSO.md").read_text(encoding="utf-8")
    assert "já vencido" in texto


def test_teses_por_especie(pasta_clientes):
    assert recursos.especies(req(servico="Aposentadoria por Idade Rural")) == ["rural", "aposentadoria"]
    assert recursos.especies(req(servico="BPC/LOAS - Idoso")) == ["bpc"]
    assert recursos.especies(req(servico="Salário-Maternidade")) == ["maternidade"]
    assert recursos.especies(req(servico="Auxílio por Incapacidade Temporária")) == ["incapacidade"]
    assert recursos.especies(req(servico="Outro serviço")) == []


def test_toda_citacao_legal_ou_jurisprudencial_tem_conferir(pasta_clientes):
    """Nunca citar sumula, tema ou artigo sem o marcador [CONFERIR] na mesma linha."""
    for especie in recursos.TESES:
        for linha in recursos.TESES[especie] + [recursos.AVISO]:
            if re.search(r"Súmula|Tema|art\.|Decreto", linha):
                assert "[CONFERIR" in linha, linha
    r = req(servico="Aposentadoria por Idade Rural", ultima_atualizacao="01/12/2026")
    texto = recursos._minuta(r, date(2026, 12, 31), True, date(2026, 12, 1), date(2026, 12, 11))
    for linha in texto.splitlines():
        if re.search(r"Súmula|Tema \d|art\. 305", linha):
            assert "[CONFERIR" in linha, linha
