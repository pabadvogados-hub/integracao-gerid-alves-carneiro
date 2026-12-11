"""Testes do verificar.py com mocks (winreg, ssl, keyring, schtasks, rede). Nao toca no registro real."""
from __future__ import annotations

import hashlib
import subprocess
import sys
import types
import urllib.error
from datetime import datetime, timedelta, timezone
from pathlib import Path
from unittest.mock import MagicMock, patch

import pytest

import verificar as v

AGORA = datetime(2026, 12, 11, 10, 0, tzinfo=timezone.utc)


def _status(item):
    return item.status


# ---------------------------------------------------------------- Python e dependencias

def test_python_ok_e_falta():
    assert _status(v.check_python((3, 12, 1, "final", 0))) == v.OK
    it = v.check_python((3, 9, 7, "final", 0))
    assert it.status == v.FALTA
    assert "3.10" in it.como_resolver


def test_dependencias_todas_ok():
    it = v.check_dependencias(achar=lambda modulo: object())
    assert it.status == v.OK


def test_dependencias_faltando_lista_pacote_pip():
    it = v.check_dependencias(achar=lambda modulo: None if modulo == "keyring" else object())
    assert it.status == v.FALTA
    assert "keyring" in it.detalhe
    assert "requirements.txt" in it.como_resolver


def test_dependencias_erro_de_import_conta_como_falta():
    def achar(modulo):
        if modulo == "pywinauto":
            raise ImportError("quebrado")
        return object()

    it = v.check_dependencias(achar=achar)
    assert it.status == v.FALTA
    assert "pywinauto" in it.detalhe


# ---------------------------------------------------------------- Chrome

def test_chrome_encontrado(tmp_path):
    exe = tmp_path / "chrome.exe"
    exe.write_text("x")
    assert v.check_chrome([tmp_path / "nada" / "chrome.exe", exe]).status == v.OK


def test_chrome_nao_encontrado(tmp_path):
    it = v.check_chrome([tmp_path / "chrome.exe"])
    assert it.status == v.FALTA
    assert "google.com/chrome" in it.como_resolver


def test_caminhos_chrome_usam_variaveis_de_ambiente(monkeypatch):
    monkeypatch.setenv("PROGRAMFILES", r"C:\Program Files")
    monkeypatch.setenv("LOCALAPPDATA", r"C:\Users\x\AppData\Local")
    caminhos = [str(p) for p in v.caminhos_chrome_padrao()]
    assert any("Program Files" in c and c.endswith("chrome.exe") for c in caminhos)
    assert any("AppData" in c for c in caminhos)


# ---------------------------------------------------------------- .env

def test_env_inexistente_falta(tmp_path):
    itens = v.check_env(tmp_path / ".env")
    assert itens[0].status == v.FALTA
    assert "instalar.bat" in itens[0].como_resolver


def test_env_sem_gerid_url_falta(tmp_path):
    arq = tmp_path / ".env"
    arq.write_text("GERID_URL=\nPASTA_CLIENTES=C:/x\nSISTEMA_URL=\n", encoding="utf-8")
    itens = {i.nome: i for i in v.check_env(arq)}
    assert itens["GERID_URL preenchido"].status == v.FALTA
    assert "PASTA_CLIENTES" not in itens  # preenchida no arquivo, sem aviso
    assert itens["SISTEMA_URL"].status == v.AVISO


def test_env_com_gerid_url_ok_e_aspas(tmp_path):
    arq = tmp_path / ".env"
    arq.write_text('# comentario\nGERID_URL="https://atendimento.inss.gov.br"\nPASTA_CLIENTES=C:/c\n'
                   'SISTEMA_URL=https://sis.exemplo\n', encoding="utf-8-sig")
    itens = {i.nome: i for i in v.check_env(arq)}
    assert itens["GERID_URL preenchido"].status == v.OK
    assert itens["GERID_URL preenchido"].detalhe == "https://atendimento.inss.gov.br"
    assert "PASTA_CLIENTES" not in itens


# ---------------------------------------------------------------- PIN

def test_pin_cadastrado_nao_exibe_valor():
    segredo = "9X7-segredo-123"
    it = v.check_pin(obter_senha=lambda servico, usuario: segredo)
    assert it.status == v.OK
    assert segredo not in it.detalhe
    assert segredo not in it.como_resolver
    assert segredo not in it.nome


def test_pin_ausente_falta():
    it = v.check_pin(obter_senha=lambda servico, usuario: None)
    assert it.status == v.FALTA
    assert "python -m gerid pin" in it.como_resolver


def test_pin_servico_consultado_e_o_correto():
    chamadas = []

    def obter(servico, usuario):
        chamadas.append((servico, usuario))
        return "x"

    v.check_pin(obter_senha=obter)
    assert chamadas == [("gerid-token-a3", "pin")]


def test_pin_erro_no_keyring_falta_sem_expor_mensagem():
    def obter(servico, usuario):
        raise RuntimeError("mensagem que nao deve aparecer")

    it = v.check_pin(obter_senha=obter)
    assert it.status == v.FALTA
    assert "RuntimeError" in it.detalhe
    assert "nao deve aparecer" not in it.detalhe


# ---------------------------------------------------------------- politica do Chrome (winreg mockado)

def _fake_winreg(valores_por_hive: dict):
    """valores_por_hive: {'HKLM': [str,...], 'HKCU': [str,...]}; chave ausente = OSError."""
    fake = types.ModuleType("winreg")
    fake.HKEY_LOCAL_MACHINE = "HKLM"
    fake.HKEY_CURRENT_USER = "HKCU"

    class Chave:
        def __init__(self, dados):
            self.dados = dados

        def __enter__(self):
            return self

        def __exit__(self, *exc):
            return False

    def OpenKey(raiz, caminho):
        if raiz not in valores_por_hive:
            raise OSError("chave nao existe")
        return Chave(valores_por_hive[raiz])

    def EnumValue(chave, i):
        if i >= len(chave.dados):
            raise OSError("fim")
        return ("1", chave.dados[i], 1)

    fake.OpenKey = OpenKey
    fake.EnumValue = EnumValue
    return fake


def test_ler_politica_chrome_le_hklm_e_hkcu():
    regra = '{"pattern":"https://[*.]acesso.gov.br","filter":{"SUBJECT":{"CN":"MARIA"}}}'
    fake = _fake_winreg({"HKCU": [regra], "HKLM": []})
    with patch.dict(sys.modules, {"winreg": fake}):
        entradas = v.ler_politica_chrome()
    assert entradas == [("HKCU", regra)]


def test_politica_ok_quando_ha_regra_gov_br():
    regra = '{"pattern":"https://[*.]acesso.gov.br"}'
    fake = _fake_winreg({"HKLM": [regra]})
    with patch.dict(sys.modules, {"winreg": fake}):
        it = v.check_politica_chrome()
    assert it.status == v.OK
    assert "HKLM" in it.detalhe


def test_politica_falta_sem_chave():
    fake = _fake_winreg({})
    with patch.dict(sys.modules, {"winreg": fake}):
        it = v.check_politica_chrome()
    assert it.status == v.FALTA
    assert "configurar_certificado.ps1" in it.como_resolver


def test_politica_falta_quando_regra_e_de_outro_site():
    fake = _fake_winreg({"HKCU": ['{"pattern":"https://outro.site"}']})
    with patch.dict(sys.modules, {"winreg": fake}):
        assert v.check_politica_chrome().status == v.FALTA


def test_politica_sem_winreg_vira_aviso():
    def ler():
        raise ImportError("sem winreg")

    assert v.check_politica_chrome(ler=ler).status == v.AVISO


# ---------------------------------------------------------------- certificado A3

def _decoder_falso(validade_dias: int, emissor: str = "AC SAFEWEB ICP-Brasil", cn: str = "MARIA"):
    def decodificar(der: bytes):
        return {"cn": cn, "emissor": emissor, "fim": AGORA + timedelta(days=validade_dias)}
    return decodificar


def test_certificado_ok_com_chave_e_validade_longa():
    der = b"cert-1"
    it = v.check_certificado(listar=lambda: [der], com_chave={hashlib.sha1(der).hexdigest().upper()},
                             decodificar=_decoder_falso(400), agora=AGORA)
    assert it.status == v.OK
    assert "MARIA" in it.detalhe


def test_certificado_vence_em_menos_de_30_dias_avisa():
    der = b"cert-2"
    it = v.check_certificado(listar=lambda: [der], com_chave={hashlib.sha1(der).hexdigest().upper()},
                             decodificar=_decoder_falso(12), agora=AGORA)
    assert it.status == v.AVISO
    assert "renovacao" in it.como_resolver


def test_certificado_sem_chave_privada_falta():
    der = b"cert-3"
    it = v.check_certificado(listar=lambda: [der], com_chave=set(),
                             decodificar=_decoder_falso(400), agora=AGORA)
    assert it.status == v.FALTA
    assert "sem chave privada" in it.detalhe


def test_certificado_so_vencido_falta():
    der = b"cert-4"
    it = v.check_certificado(listar=lambda: [der], com_chave={hashlib.sha1(der).hexdigest().upper()},
                             decodificar=_decoder_falso(-5), agora=AGORA)
    assert it.status == v.FALTA
    assert "vencidos" in it.detalhe


def test_certificado_repositorio_vazio_falta():
    it = v.check_certificado(listar=lambda: [], com_chave=set(), agora=AGORA)
    assert it.status == v.FALTA


def test_certificado_erro_ao_listar_falta():
    def listar():
        raise OSError("sem store")

    it = v.check_certificado(listar=listar, com_chave=set(), agora=AGORA)
    assert it.status == v.FALTA


def test_certificado_nao_icp_brasil_avisa():
    der = b"cert-5"
    it = v.check_certificado(listar=lambda: [der], com_chave={hashlib.sha1(der).hexdigest().upper()},
                             decodificar=_decoder_falso(400, emissor="Empresa X"), agora=AGORA)
    assert it.status == v.AVISO
    assert "ICP" in it.detalhe


def test_certificado_sem_verificacao_de_chave_avisa():
    der = b"cert-6"
    with patch.object(v, "thumbprints_com_chave", side_effect=OSError("x")):
        it = v.check_certificado(listar=lambda: [der], decodificar=_decoder_falso(400), agora=AGORA)
    assert it.status == v.AVISO
    assert "nao verificada" in it.detalhe


def test_thumbprints_com_chave_le_saida_do_powershell():
    thumb = "A" * 40
    rodar = MagicMock(return_value=MagicMock(returncode=0, stdout=f"{thumb.lower()}\r\nruido\r\n"))
    assert v.thumbprints_com_chave(rodar=rodar) == {thumb}


def test_parse_not_after_formato_ssl():
    dt = v.parse_not_after("Dec 11 12:00:00 2027 GMT")
    assert dt == datetime(2027, 12, 11, 12, 0, tzinfo=timezone.utc)


# ---------------------------------------------------------------- tarefa agendada

def test_tarefa_existe_ok():
    rodar = MagicMock(return_value=MagicMock(returncode=0, stdout="", stderr=""))
    assert v.check_tarefa(rodar=rodar).status == v.OK
    assert rodar.call_args[0][0][:3] == ["schtasks", "/query", "/tn"]


def test_tarefa_nao_existe_falta():
    rodar = MagicMock(return_value=MagicMock(returncode=1, stdout="", stderr=""))
    it = v.check_tarefa(rodar=rodar)
    assert it.status == v.FALTA
    assert "agendar_diario.ps1" in it.como_resolver


def test_rodar_oculto_usa_create_no_window():
    with patch.object(v.subprocess, "run") as run:
        run.return_value = MagicMock(returncode=0)
        v.rodar_oculto(["schtasks", "/query"], timeout=5)
    kwargs = run.call_args.kwargs
    assert kwargs["creationflags"] == getattr(subprocess, "CREATE_NO_WINDOW", 0)
    assert kwargs["stdin"] == subprocess.DEVNULL


# ---------------------------------------------------------------- sessao e leituras

def test_sessao_sem_arquivos_avisa(tmp_path):
    itens = {i.nome: i for i in v.check_sessao(tmp_path, agora=datetime(2026, 12, 11))}
    assert itens["Sessao gov.br salva"].status == v.AVISO
    assert itens["Leituras feitas"].status == v.AVISO
    assert "gerid consultar" in itens["Leituras feitas"].como_resolver


def test_sessao_expirada_falta(tmp_path):
    (tmp_path / "saida").mkdir()
    (tmp_path / "saida" / "SESSAO_EXPIRADA.txt").write_text("Sessao caiu no login\n", encoding="utf-8")
    itens = v.check_sessao(tmp_path, agora=datetime(2026, 12, 11))
    falhas = [i for i in itens if i.status == v.FALTA]
    assert len(falhas) == 1
    assert "Sessao caiu" in falhas[0].detalhe


def test_leitura_recente_ok(tmp_path):
    (tmp_path / "saida").mkdir()
    (tmp_path / "saida" / "resumo_2026-12-10.md").write_text("x", encoding="utf-8")
    (tmp_path / ".sessao").mkdir()
    (tmp_path / ".sessao" / "storage_state.json").write_text("{}", encoding="utf-8")
    itens = {i.nome: i for i in v.check_sessao(tmp_path, agora=datetime(2026, 12, 11))}
    assert itens["Sessao gov.br salva"].status == v.OK
    assert itens["Leituras feitas"].status == v.OK


def test_leitura_antiga_avisa(tmp_path):
    (tmp_path / "saida").mkdir()
    (tmp_path / "saida" / "resumo_2026-12-01.md").write_text("x", encoding="utf-8")
    itens = {i.nome: i for i in v.check_sessao(tmp_path, agora=datetime(2026, 12, 11))}
    assert itens["Leituras feitas"].status == v.AVISO
    assert "10 dias" in itens["Leituras feitas"].detalhe


# ---------------------------------------------------------------- URLs

def _abrir_ok(status=200):
    resp = MagicMock()
    resp.status = status
    resp.__enter__.return_value = resp
    resp.__exit__.return_value = False
    return MagicMock(return_value=resp)


def test_url_vazia_obrigatoria_falta():
    assert v.check_url("GERID acessivel", "", True).status == v.FALTA


def test_url_vazia_opcional_avisa():
    assert v.check_url("Sistema", "", False).status == v.AVISO


def test_url_respondendo_ok():
    it = v.check_url("Sistema", "https://sistema.exemplo", False, abrir=_abrir_ok(200))
    assert it.status == v.OK


def test_url_405_no_head_ainda_e_ok():
    erro = urllib.error.HTTPError("https://x", 405, "Method Not Allowed", None, None)
    it = v.check_url("Sistema", "https://x", True, abrir=MagicMock(side_effect=erro))
    assert it.status == v.OK


def test_url_erro_5xx_avisa():
    erro = urllib.error.HTTPError("https://x", 503, "Unavailable", None, None)
    it = v.check_url("Sistema", "https://x", True, abrir=MagicMock(side_effect=erro))
    assert it.status == v.AVISO


def test_url_sem_conexao_falta_quando_obrigatoria():
    erro = urllib.error.URLError("sem rede")
    it = v.check_url("GERID", "https://gerid.exemplo", True, abrir=MagicMock(side_effect=erro))
    assert it.status == v.FALTA
    assert "URLError" in it.detalhe


# ---------------------------------------------------------------- saida final

def test_imprimir_pronto_sem_faltas(capsys):
    itens = [v.Item("A", v.OK, "ok"), v.Item("B", v.AVISO, "cuidado", "conferir")]
    assert v.imprimir(itens) == 0
    saida = capsys.readouterr().out
    assert "PRONTO" in saida
    assert "[AVISO]" in saida
    assert "PENDENCIAS" not in saida


def test_imprimir_lista_pendencias(capsys):
    itens = [v.Item("A", v.FALTA, "nao tem", "faca X"), v.Item("B", v.OK, "ok")]
    assert v.imprimir(itens) == 1
    saida = capsys.readouterr().out
    assert "PENDENCIAS (1)" in saida
    assert "faca X" in saida
    assert "PRONTO" not in saida


def test_executar_nunca_levanta_e_retorna_itens():
    with patch.object(v, "check_pin", return_value=v.Item("PIN", v.OK, "x")), \
         patch.object(v, "check_certificado", return_value=v.Item("Cert", v.OK, "x")), \
         patch.object(v, "check_tarefa", return_value=v.Item("Tarefa", v.OK, "x")), \
         patch.object(v, "check_politica_chrome", return_value=v.Item("Pol", v.OK, "x")), \
         patch.object(v, "check_url", return_value=v.Item("URL", v.OK, "x")):
        itens = v.executar()
    assert len(itens) >= 8
    assert all(isinstance(i, v.Item) for i in itens)
