"""Testes offline dos avisos (sem rede e sem e-mail real). Rodar: python -m pytest -q"""
import json
import smtplib
import urllib.error
import urllib.request
from datetime import date, datetime

import pytest

from gerid import config, notificar
from gerid.modelos import normalizar

TELAS = config.carregar_telas()
HOJE = date(2026, 12, 11)
VARIAVEIS = ["NOTIF_SMTP_HOST", "NOTIF_SMTP_PORT", "NOTIF_SMTP_USER", "NOTIF_SMTP_SENHA", "NOTIF_EMAIL_PARA",
             "NOTIF_ZAPI_INSTANCIA", "NOTIF_ZAPI_TOKEN", "NOTIF_ZAPI_CLIENT_TOKEN", "NOTIF_WHATS_PARA",
             "NOTIF_WEBHOOK_URL"]


@pytest.fixture(autouse=True)
def ambiente(tmp_path, monkeypatch):
    """Sem canais configurados por padrao (o .env real nao pode vazar para o teste)."""
    for nome in VARIAVEIS:
        monkeypatch.delenv(nome, raising=False)
    (tmp_path / "saida").mkdir()
    monkeypatch.setattr(config, "PASTA_SAIDA", tmp_path / "saida")
    monkeypatch.setattr(config, "PASTA_DADOS", tmp_path / "dados")
    monkeypatch.setattr(config, "ALERTA_DIAS", 5)
    return tmp_path


class FakeResp:
    def __init__(self, status=200):
        self.status = status

    def __enter__(self):
        return self

    def __exit__(self, *a):
        return False

    def read(self):
        return b""


def fake_urlopen(chamadas, erro=None):
    def _f(req, timeout=None):
        chamadas.append(req)
        if erro is not None:
            raise erro
        return FakeResp()
    return _f


def instalar_smtp(monkeypatch, registro, erro=None):
    class FalsoSMTP:
        def __init__(self, host, porta, timeout=None):
            if erro is not None:
                raise erro
            self.host, self.porta = host, porta
            self.tls = False
            self.login_args = None
            self.msg = None
            registro.append(self)

        def __enter__(self):
            return self

        def __exit__(self, *a):
            return False

        def starttls(self):
            self.tls = True

        def login(self, usuario, senha):
            self.login_args = (usuario, senha)

        def send_message(self, msg):
            self.msg = msg

    monkeypatch.setattr(smtplib, "SMTP", FalsoSMTP)
    monkeypatch.setattr(smtplib, "SMTP_SSL", FalsoSMTP)


def req(**kw):
    return normalizar(kw, TELAS, 30)


def cenario():
    urgente = req(protocolo="111", requerente="MARIA APARECIDA SILVA SANTOS", servico="Aposentadoria Rural",
                  status="Exigência", prazo="13/12/2026", cpf="123.456.789-09")
    vencida = req(protocolo="222", requerente="JOAO PEDRO LIMA", servico="BPC 123.456.789-09",
                  status="Exigência", prazo="10/12/2026")
    ok = req(protocolo="333", requerente="ANA BEATRIZ MOTA", servico="Salário-Maternidade", status="Em análise")
    novo = req(protocolo="444", requerente="CARLOS EDUARDO RAMOS", servico="BPC/LOAS 123.456.789-09",
               status="Em análise")
    reqs = [urgente, vencida, ok]
    mudancas = {"mudaram": [(ok, "Exigência")], "novos": [novo], "sumiram": ["555"], "primeira_vez": False}
    return reqs, mudancas


def test_formatacao_do_aviso_curto():
    reqs, mudancas = cenario()
    texto = notificar.montar_aviso_curto(reqs, mudancas, HOJE)
    assert "3 requerimento(s)" in texto
    assert "URGENTE" in texto
    assert "111" in texto and "13/12/2026" in texto and "faltam 2 dia(s)" in texto
    assert "222" in texto and "VENCIDA" in texto
    assert "Mudaram de status (1)" in texto and "Exigência -> Em análise" in texto
    assert "Novos (1)" in texto
    assert "555" in texto
    assert len(texto) < 1000


def test_aviso_curto_sem_urgencia_nem_mudancas():
    texto = notificar.montar_aviso_curto([req(protocolo="9", requerente="X Y", status="Em análise")], {}, HOJE)
    assert "URGENTE" not in texto and "Mudaram" not in texto
    assert "Exigencias em aberto: 0" in texto


def test_anonimiza_nomes_e_cpf():
    reqs, mudancas = cenario()
    texto = notificar.montar_aviso_curto(reqs, mudancas, HOJE)
    assert "Maria S." in texto and "Joao L." in texto and "Ana M." in texto
    assert "SILVA" not in texto and "APARECIDA" not in texto and "PEDRO" not in texto
    assert "123.456.789-09" not in texto and "123456789" not in texto
    assert "<cpf>" in texto  # CPF que veio no campo de servico foi mascarado


def test_sem_emoji():
    reqs, mudancas = cenario()
    texto = notificar.montar_aviso_curto(reqs, mudancas, HOJE) + notificar.aviso_falha("x")
    assert all(ord(c) < 0x2000 for c in texto)


def test_aviso_falha_texto():
    t = notificar.aviso_falha("sessao caiu, CPF 123.456.789-09", agora=datetime(2026, 12, 11, 7, 0))
    assert "token espetado" in t and "PC ligado" in t and "11/12/2026 07:00" in t
    assert "123.456.789-09" not in t and "<cpf>" in t


def test_webhook_manda_json_post(monkeypatch):
    chamadas = []
    monkeypatch.setenv("NOTIF_WEBHOOK_URL", "https://hook.exemplo/x")
    monkeypatch.setattr(urllib.request, "urlopen", fake_urlopen(chamadas))
    status = notificar.enviar("corpo", "assunto", anexar_resumo=False, hoje=HOJE)
    assert "webhook: enviado (HTTP 200)" in status
    r = chamadas[0]
    assert r.get_method() == "POST"
    assert json.loads(r.data) == {"texto": "corpo", "assunto": "assunto"}


def test_canal_nao_configurado_e_pulado(monkeypatch):
    chamadas, smtp = [], []
    monkeypatch.setattr(urllib.request, "urlopen", fake_urlopen(chamadas))
    instalar_smtp(monkeypatch, smtp)
    status = notificar.enviar("oi", "assunto", anexar_resumo=False, hoje=HOJE)
    assert len(status) == 3 and all("pulado" in s for s in status)
    assert chamadas == [] and smtp == []


def test_zapi_envia_para_cada_numero_da_equipe(monkeypatch):
    chamadas = []
    monkeypatch.setenv("NOTIF_ZAPI_INSTANCIA", "inst1")
    monkeypatch.setenv("NOTIF_ZAPI_TOKEN", "tok1")
    monkeypatch.setenv("NOTIF_ZAPI_CLIENT_TOKEN", "cli1")
    monkeypatch.setenv("NOTIF_WHATS_PARA", "5511999999999, 5511888888888")
    monkeypatch.setattr(urllib.request, "urlopen", fake_urlopen(chamadas))
    status = notificar.enviar("msg", "ass", anexar_resumo=False, hoje=HOJE)
    assert "whatsapp: enviado (2/2)" in status
    assert len(chamadas) == 2
    r0 = chamadas[0]
    assert r0.full_url == "https://api.z-api.io/instances/inst1/token/tok1/send-text"
    assert r0.get_header("Client-token") == "cli1"
    assert json.loads(r0.data) == {"phone": "5511999999999", "message": "msg"}


def test_zapi_erro_nao_derruba_e_nao_vaza_token(monkeypatch):
    monkeypatch.setenv("NOTIF_ZAPI_INSTANCIA", "inst1")
    monkeypatch.setenv("NOTIF_ZAPI_TOKEN", "tok1")
    monkeypatch.setenv("NOTIF_WHATS_PARA", "5511999999999")
    monkeypatch.setattr(urllib.request, "urlopen", fake_urlopen([], urllib.error.URLError("rede caiu tok1")))
    status = notificar.enviar("msg", "ass", anexar_resumo=False, hoje=HOJE)
    w = next(s for s in status if s.startswith("whatsapp"))
    assert w.startswith("whatsapp: erro") and "tok1" not in w


def test_email_com_resumo_anexado(monkeypatch, ambiente):
    smtp = []
    instalar_smtp(monkeypatch, smtp)
    monkeypatch.setenv("NOTIF_SMTP_HOST", "smtp.exemplo.com")
    monkeypatch.setenv("NOTIF_SMTP_PORT", "587")
    monkeypatch.setenv("NOTIF_SMTP_USER", "robo@exemplo.com")
    monkeypatch.setenv("NOTIF_SMTP_SENHA", "segredo")
    monkeypatch.setenv("NOTIF_EMAIL_PARA", "a@exemplo.com, b@exemplo.com")
    (config.PASTA_SAIDA / f"resumo_{HOJE.isoformat()}.md").write_text("# resumo", encoding="utf-8")
    status = notificar.enviar("corpo", "Assunto X", hoje=HOJE)
    s = smtp[0]
    assert s.tls and s.login_args == ("robo@exemplo.com", "segredo")
    assert s.msg["Subject"] == "Assunto X"
    assert [p.get_filename() for p in s.msg.iter_attachments()] == [f"resumo_{HOJE.isoformat()}.md"]
    assert "email: enviado para 2 destinatario(s)" in status


def test_email_erro_capturado_e_senha_mascarada(monkeypatch):
    smtp = []
    instalar_smtp(monkeypatch, smtp, erro=smtplib.SMTPException("senha segredo recusada"))
    monkeypatch.setenv("NOTIF_SMTP_HOST", "smtp.exemplo.com")
    monkeypatch.setenv("NOTIF_SMTP_SENHA", "segredo")
    monkeypatch.setenv("NOTIF_EMAIL_PARA", "a@exemplo.com")
    status = notificar.enviar("c", "a", anexar_resumo=False, hoje=HOJE)
    e = next(s for s in status if s.startswith("email"))
    assert e.startswith("email: erro") and "segredo" not in e


def test_falha_so_uma_vez_por_dia(monkeypatch):
    chamadas = []
    monkeypatch.setenv("NOTIF_WEBHOOK_URL", "https://hook.exemplo/x")
    monkeypatch.setattr(urllib.request, "urlopen", fake_urlopen(chamadas))
    s1 = notificar.enviar_falha("sessao caiu", hoje=HOJE)
    assert "webhook: enviado (HTTP 200)" in s1
    s2 = notificar.enviar_falha("de novo", hoje=HOJE)
    assert "ja enviado" in s2[0] and len(chamadas) == 1
    notificar.enviar_falha("dia seguinte", hoje=date(2026, 12, 12))
    assert len(chamadas) == 2


def test_falha_sem_canal_nao_marca_o_dia(monkeypatch, ambiente):
    chamadas = []
    monkeypatch.setattr(urllib.request, "urlopen", fake_urlopen(chamadas))
    notificar.enviar_falha("sem canal", hoje=HOJE)
    assert not (config.PASTA_DADOS / notificar.ARQ_MARCA).exists()
    monkeypatch.setenv("NOTIF_WEBHOOK_URL", "https://hook.exemplo/x")
    notificar.enviar_falha("agora com canal", hoje=HOJE)
    assert len(chamadas) == 1


def test_enviar_nunca_levanta(monkeypatch):
    monkeypatch.setenv("NOTIF_WEBHOOK_URL", "https://hook.exemplo/x")
    monkeypatch.setattr(urllib.request, "urlopen", fake_urlopen([], RuntimeError("estouro")))
    status = notificar.enviar("x", "y", anexar_resumo=False, hoje=HOJE)
    assert any(s.startswith("webhook: erro") for s in status)
