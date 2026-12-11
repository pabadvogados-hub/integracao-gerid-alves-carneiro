"""Testes offline da saude da rotina (sem certificado real, sem rede). Rodar: python -m pytest -q"""
import json
import ssl
from datetime import datetime, timedelta, timezone

import pytest

from gerid import config, saude

AGORA = datetime(2026, 12, 11, 12, 0, 0)
CERTIFICADO_REAL = saude.certificado_a3  # guardado antes do fixture trocar por um stub


@pytest.fixture(autouse=True)
def ambiente(tmp_path, monkeypatch):
    """Tudo dentro de tmp_path: nada toca o .dados, a saida ou o certificado do PC."""
    monkeypatch.delenv("CERT_CN", raising=False)
    monkeypatch.setattr(config, "RAIZ", tmp_path)
    monkeypatch.setattr(config, "PASTA_DADOS", tmp_path / ".dados")
    monkeypatch.setattr(config, "PASTA_SAIDA", tmp_path / "saida")
    monkeypatch.setattr(config, "PASTA_CLIENTES", "")
    (tmp_path / "saida").mkdir()
    # padroes sem rede e sem certificado: cada teste sobrescreve o que precisar
    monkeypatch.setattr(saude, "certificado_a3", lambda: {
        "disponivel": True, "titular": "TESTE", "emissor": "AC TESTE", "validade": "01/01/2027",
        "dias_para_vencer": 200, "ambiguo": False, "motivo": ""})
    monkeypatch.setattr(saude, "espaco_disco", lambda: {
        "livre_gb": 50.0, "total_gb": 100.0, "percentual_livre": 50.0, "erro": ""})
    return tmp_path


def _gravar_execucoes(entradas):
    arq = config.PASTA_DADOS / "execucoes.json"
    arq.parent.mkdir(parents=True, exist_ok=True)
    arq.write_text(json.dumps(entradas), encoding="utf-8")


def _exec(horas_atras, ok=True):
    quando = AGORA - timedelta(hours=horas_atras)
    return {"quando": quando.isoformat(timespec="seconds"), "ok": ok, "motivo": "", "qtd": 1}


def _der_cert(cn, issuer_cn, dias):
    from cryptography import x509
    from cryptography.hazmat.primitives import hashes
    from cryptography.hazmat.primitives.asymmetric import ec
    from cryptography.hazmat.primitives.serialization import Encoding
    from cryptography.x509.oid import NameOID

    chave = ec.generate_private_key(ec.SECP256R1())
    agora = datetime.now(timezone.utc).replace(tzinfo=None)
    cert = (
        x509.CertificateBuilder()
        .subject_name(x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, cn)]))
        .issuer_name(x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, issuer_cn)]))
        .public_key(chave.public_key())
        .serial_number(x509.random_serial_number())
        .not_valid_before(agora - timedelta(days=1))
        .not_valid_after(agora + timedelta(days=dias))
        .sign(chave, hashes.SHA256())
    )
    return cert.public_bytes(Encoding.DER)


# ---------- registro e leitura ----------

def test_registrar_execucao_grava_historico(ambiente):
    saude.registrar_execucao(True, "", 7)
    saude.registrar_execucao(False, "sessao expirada", 0)
    dados = json.loads((config.PASTA_DADOS / "execucoes.json").read_text(encoding="utf-8"))
    assert [e["ok"] for e in dados] == [True, False]
    assert dados[0]["qtd"] == 7
    assert dados[1]["motivo"] == "sessao expirada"


def test_historico_limitado(ambiente):
    _gravar_execucoes([_exec(i) for i in range(saude.MAX_HISTORICO + 10)])
    saude.registrar_execucao(True, "", 1)
    dados = json.loads((config.PASTA_DADOS / "execucoes.json").read_text(encoding="utf-8"))
    assert len(dados) == saude.MAX_HISTORICO


# ---------- avaliar: leitura e falhas ----------

def test_tudo_ok_com_leitura_recente(ambiente):
    _gravar_execucoes([_exec(30, ok=True), _exec(2, ok=True)])
    s = saude.avaliar(AGORA)
    assert s["nivel"] == "ok"
    assert s["alertas"] == []
    assert s["horas_desde_ultima"] == 2.0
    assert s["ultima_leitura_ok"] == (AGORA - timedelta(hours=2)).isoformat(timespec="seconds")
    assert s["leituras_falhas_seguidas"] == 0


def test_sem_leitura_ha_mais_de_26h_e_critico(ambiente):
    _gravar_execucoes([_exec(27)])
    s = saude.avaliar(AGORA)
    assert s["nivel"] == "critico"
    assert any("sem leitura" in a for a in s["alertas"])


def test_25h_sem_leitura_ainda_ok(ambiente):
    _gravar_execucoes([_exec(25)])
    assert saude.avaliar(AGORA)["nivel"] == "ok"


def test_tres_falhas_seguidas_e_critico(ambiente):
    _gravar_execucoes([_exec(10), _exec(8, False), _exec(4, False), _exec(1, False)])
    s = saude.avaliar(AGORA)
    assert s["leituras_falhas_seguidas"] == 3
    assert s["nivel"] == "critico"
    assert any("falha" in a for a in s["alertas"])


def test_duas_falhas_nao_sao_criticas(ambiente):
    _gravar_execucoes([_exec(10), _exec(4, False), _exec(1, False)])
    s = saude.avaliar(AGORA)
    assert s["leituras_falhas_seguidas"] == 2
    assert s["nivel"] == "ok"


def test_sucesso_zera_contagem_de_falhas(ambiente):
    _gravar_execucoes([_exec(9, False), _exec(8, False), _exec(7, False), _exec(1, True)])
    s = saude.avaliar(AGORA)
    assert s["leituras_falhas_seguidas"] == 0
    assert s["nivel"] == "ok"


def test_sem_nenhum_historico_e_atencao(ambiente):
    s = saude.avaliar(AGORA)
    assert s["nivel"] == "atencao"
    assert s["horas_desde_ultima"] is None
    assert s["fonte_historico"] == "nenhum"


def test_fallback_le_logs_quando_nao_ha_execucoes(ambiente):
    log_dir = config.RAIZ / "logs"
    log_dir.mkdir()
    linhas = [
        "2026-12-11 07:00:01,000 INFO Resumo: x",
        "2026-12-11 08:00:01,000 ERROR Nenhum requerimento lido",
    ]
    (log_dir / "gerid_2026-12.log").write_text("\n".join(linhas) + "\n", encoding="utf-8")
    s = saude.avaliar(datetime(2026, 12, 11, 12, 0, 0))
    assert s["fonte_historico"] == "logs"
    assert s["ultima_leitura_ok"] == "2026-12-11T07:00:01"
    assert s["leituras_falhas_seguidas"] == 1
    assert s["nivel"] == "ok"


# ---------- certificado ----------

def test_certificado_vence_em_menos_de_30_dias_e_atencao(monkeypatch):
    monkeypatch.setattr(saude, "certificado_a3", lambda: {
        "disponivel": True, "titular": "TESTE", "emissor": "AC", "validade": "x",
        "dias_para_vencer": 12, "ambiguo": False, "motivo": ""})
    _gravar_execucoes([_exec(1)])
    s = saude.avaliar(AGORA)
    assert s["nivel"] == "atencao"
    assert any("vence em 12 dias" in a for a in s["alertas"])


def test_certificado_vencido_e_critico(monkeypatch):
    monkeypatch.setattr(saude, "certificado_a3", lambda: {
        "disponivel": True, "titular": "TESTE", "emissor": "AC", "validade": "x",
        "dias_para_vencer": -3, "ambiguo": False, "motivo": ""})
    _gravar_execucoes([_exec(1)])
    assert saude.avaliar(AGORA)["nivel"] == "critico"


def test_certificado_nao_lido_e_atencao(monkeypatch):
    monkeypatch.setattr(saude, "certificado_a3", lambda: {
        "disponivel": False, "titular": None, "emissor": None, "validade": None,
        "dias_para_vencer": None, "ambiguo": False, "motivo": "token A3 espetado?"})
    _gravar_execucoes([_exec(1)])
    s = saude.avaliar(AGORA)
    assert s["nivel"] == "atencao"
    assert any("nao lido" in a for a in s["alertas"])


def test_certificado_real_parse_sem_cpf_e_filtro_por_cn(monkeypatch, ambiente):
    pytest.importorskip("cryptography")
    entradas = [
        (_der_cert("OUTRA PESSOA:98765432100", "AC TESTE", 400), "x509_asn", set()),
        (_der_cert("FULANO DE TAL:12345678901", "AC SOLUTI Multipla", 100), "x509_asn", set()),
        (_der_cert("bdcdef", "MS-Organization-Access", 3000), "x509_asn", set()),  # nao e ICP: ignorado
        (b"lixo", "x509_asn", set()),  # DER invalido: ignorado
    ]
    monkeypatch.setattr(ssl, "enum_certificates", lambda store: entradas, raising=False)

    # sem filtro: pega a de validade mais longa e marca ambiguo (dois titulares)
    s = CERTIFICADO_REAL()
    assert s["disponivel"] is True
    assert s["titular"] == "OUTRA PESSOA"
    assert s["ambiguo"] is True
    assert "12345678901" not in json.dumps(s) and "98765432100" not in json.dumps(s)

    # com CERT_CN: so o titular escolhido
    monkeypatch.setenv("CERT_CN", "fulano")
    s = CERTIFICADO_REAL()
    assert s["titular"] == "FULANO DE TAL"
    assert s["emissor"] == "AC SOLUTI Multipla"
    assert s["ambiguo"] is False
    assert 98 <= s["dias_para_vencer"] <= 100


def test_certificado_sem_repositorio_nao_quebra(monkeypatch, ambiente):
    def sem_repositorio(store):
        raise OSError("sem acesso")
    monkeypatch.setattr(ssl, "enum_certificates", sem_repositorio, raising=False)
    s = CERTIFICADO_REAL()
    assert s["disponivel"] is False
    assert "indisponivel" in s["motivo"] or "nenhum" in s["motivo"]


def test_so_certificado_nao_icp_vira_nao_lido(monkeypatch, ambiente):
    entradas = [(_der_cert("bdcdef", "MS-Organization-Access", 3000), "x509_asn", set())]
    monkeypatch.setattr(ssl, "enum_certificates", lambda store: entradas, raising=False)
    s = CERTIFICADO_REAL()
    assert s["disponivel"] is False
    assert "ICP" in s["motivo"]


def test_titular_remove_cpf():
    assert saude._titular_sem_cpf("FULANO DE TAL:12345678901") == "FULANO DE TAL"
    assert saude._titular_sem_cpf("FULANO 123.456.789-01") == "FULANO"
    assert saude._titular_sem_cpf("SO NOME") == "SO NOME"


# ---------- lotes, disco e gravacao ----------

def test_lote_pendente_mais_de_um_dia_e_atencao(ambiente):
    (config.PASTA_SAIDA / "lote_PENDENTE_2026-12-09.json").write_text("{}", encoding="utf-8")
    _gravar_execucoes([_exec(1)])
    s = saude.avaliar(AGORA)
    assert s["lotes_pendentes"]["quantidade"] == 1
    assert s["lotes_pendentes"]["dias_mais_antigo"] == 2
    assert s["nivel"] == "atencao"
    assert any("pendente" in a for a in s["alertas"])


def test_lote_pendente_de_hoje_nao_alerta(ambiente):
    (config.PASTA_SAIDA / "lote_PENDENTE_2026-12-11.json").write_text("{}", encoding="utf-8")
    _gravar_execucoes([_exec(1)])
    s = saude.avaliar(AGORA)
    assert s["lotes_pendentes"]["quantidade"] == 1
    assert s["nivel"] == "ok"


def test_pouco_disco_e_atencao(monkeypatch):
    monkeypatch.setattr(saude, "espaco_disco", lambda: {
        "livre_gb": 1.2, "total_gb": 100.0, "percentual_livre": 1.2, "erro": ""})
    _gravar_execucoes([_exec(1)])
    s = saude.avaliar(AGORA)
    assert s["nivel"] == "atencao"
    assert any("disco" in a for a in s["alertas"])


def test_gravar_escreve_saida_saude_json(ambiente):
    _gravar_execucoes([_exec(1)])
    estado = saude.avaliar(AGORA)
    arq = saude.gravar(estado)
    assert arq == config.PASTA_SAIDA / "saude.json"
    lido = json.loads(arq.read_text(encoding="utf-8"))
    assert lido["nivel"] == "ok"
    assert set(lido) >= {"nivel", "alertas", "ultima_leitura_ok", "horas_desde_ultima",
                         "leituras_falhas_seguidas", "certificado_a3", "lotes_pendentes", "disco"}
