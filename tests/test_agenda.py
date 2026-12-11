"""Testes offline da agenda de prazos (ICS + upsert Google fake). Rodar: python -m pytest -q tests/test_agenda.py"""
from datetime import date

import pytest

from gerid import agenda
from gerid.modelos import Requerimento


def req(**kw):
    base = dict(protocolo="1234567890", requerente="Maria Exemplo Silva", cpf="123.456.789-09",
                servico="Aposentadoria por idade", status="Em exigencia", unidade="APS Exemplo",
                categoria="exigencia", prazo_calculado="20/12/2026", prazo_estimado=False)
    base.update(kw)
    return Requerimento(**base)


@pytest.fixture
def ics(tmp_path, monkeypatch):
    destino = tmp_path / "prazos_gerid.ics"
    monkeypatch.setattr(agenda, "ARQ_ICS", destino)
    for var in ("GOOGLE_CALENDAR_ID", "GOOGLE_TOKEN_JSON"):
        monkeypatch.delenv(var, raising=False)
    return destino


def ler(caminho) -> str:
    return caminho.read_bytes().decode("utf-8")


def desdobrar(texto: str) -> list[str]:
    """Inverso do RFC 5545 3.1: junta linhas que comecam com espaco."""
    logicas: list[str] = []
    for linha in texto.split("\r\n"):
        if linha.startswith(" ") and logicas:
            logicas[-1] += linha[1:]
        else:
            logicas.append(linha)
    return logicas


def eventos_uid(texto: str) -> list[str]:
    return [l[4:] for l in desdobrar(texto) if l.startswith("UID:")]


def test_formato_basico(ics):
    caminho = agenda.gerar([req()])
    assert caminho == ics and caminho.exists()
    texto = ler(caminho)
    linhas = texto.split("\r\n")
    assert linhas[0] == "BEGIN:VCALENDAR" and linhas[-2] == "END:VCALENDAR" and linhas[-1] == ""
    assert texto.count("\n") == texto.count("\r\n"), "toda quebra de linha deve ser CRLF"
    assert "VERSION:2.0" in linhas
    assert texto.count("BEGIN:VEVENT") == texto.count("END:VEVENT") == 1
    assert "DTSTART;VALUE=DATE:20261220" in linhas
    assert "DTEND;VALUE=DATE:20261221" in linhas  # dia inteiro: fim exclusivo


def test_alarmes_3_e_1_dia_antes(ics):
    texto = ler(agenda.gerar([req()]))
    logicas = desdobrar(texto)
    assert logicas.count("BEGIN:VALARM") == 2
    assert "TRIGGER:-P3D" in logicas and "TRIGGER:-P1D" in logicas
    assert logicas.count("ACTION:DISPLAY") == 2


def test_titulo_sem_sobrenome_e_marca_estimado(ics):
    texto = ler(agenda.gerar([req(prazo_estimado=True)]))
    logicas = desdobrar(texto)
    resumo = next(l for l in logicas if l.startswith("SUMMARY:"))
    assert resumo == "SUMMARY:INSS exigência – 1234567890 – Maria (estimado)"
    assert "Silva" not in texto


def test_descricao_sem_cpf_nem_nome_completo(ics):
    extra = {"id": "x1", "titulo": "Recurso", "data": "21/12/2026",
             "descricao": "Ver CPF 123.456.789-09 e cadastro 12345678909 do cliente"}
    texto = ler(agenda.gerar([req()], [extra]))
    assert "123.456.789-09" not in texto
    assert "12345678909" not in texto
    assert "[CPF omitido]" in texto
    assert "Silva" not in texto


def test_uid_estavel_entre_execucoes(ics):
    agenda.gerar([req()])
    primeiro = eventos_uid(ler(ics))
    agenda.gerar([req()])
    segundo = eventos_uid(ler(ics))
    assert primeiro == segundo == ["1234567890-exigencia@gerid-inss.local"]


def test_uid_muda_com_protocolo_e_tipo_distinto(ics):
    agenda.gerar([req(), req(protocolo="999")], [{"id": "1234567890", "titulo": "Pericia", "data": "22/12/2026"}])
    uids = eventos_uid(ler(ics))
    assert len(uids) == 3 and len(set(uids)) == 3
    assert "1234567890-extra@gerid-inss.local" in uids


def test_filtra_apenas_exigencia_com_prazo(ics):
    reqs = [req(), req(protocolo="2", categoria="analise"), req(protocolo="3", prazo_calculado="")]
    texto = ler(agenda.gerar(reqs))
    assert eventos_uid(texto) == ["1234567890-exigencia@gerid-inss.local"]


def test_escape_virgula_ponto_e_virgula_e_barra(ics):
    extra = {"id": "e1", "titulo": "Recurso, parte; A\\B", "data": "2026-12-22",
             "descricao": "linha 1, ok; fim"}
    texto = ler(agenda.gerar([], [extra]))
    logicas = desdobrar(texto)
    assert "SUMMARY:Recurso\\, parte\\; A\\\\B" in logicas
    assert "DESCRIPTION:linha 1\\, ok\\; fim" in logicas
    assert "DTSTART;VALUE=DATE:20261222" in logicas


def test_dobra_de_linha_75_octetos(ics):
    descricao = ("Conferir documentação anexa " * 15).strip()
    extra = {"id": "long", "titulo": "Pericia médica", "data": "22/12/2026", "descricao": descricao}
    texto = ler(agenda.gerar([], [extra]))
    fisicas = texto.split("\r\n")
    assert all(len(l.encode("utf-8")) <= 75 for l in fisicas), "nenhuma linha pode passar de 75 octetos"
    continuadas = [l for l in fisicas if l.startswith(" ")]
    assert continuadas, "a descricao longa deve ter sido dobrada"
    assert all(len(l.encode("utf-8")) <= 75 for l in continuadas)
    logicas = desdobrar(texto)
    assert f"DESCRIPTION:{descricao}" in logicas


def test_dobra_nao_corta_caractere_utf8(ics):
    # Caracteres de 2 octetos em sequencia: qualquer corte no meio quebraria o decode
    extra = {"id": "acento", "titulo": "ç" * 80, "data": "22/12/2026", "descricao": "ã" * 120}
    texto = ler(agenda.gerar([], [extra]))
    assert f"SUMMARY:{'ç' * 80}" in desdobrar(texto)
    assert f"DESCRIPTION:{'ã' * 120}" in desdobrar(texto)


def test_extra_invalido_e_ignorado(ics):
    extras = [{"id": "", "titulo": "sem id", "data": "22/12/2026"},
              {"id": "ok", "titulo": "ok", "data": "data-ruim"},
              {"id": "bom", "titulo": "Bom", "data": "2026-12-23"}]
    texto = ler(agenda.gerar([], extras))
    assert eventos_uid(texto) == ["bom-extra@gerid-inss.local"]


def test_sem_google_nao_chama_api(ics, monkeypatch):
    def proibido(*a, **k):
        raise AssertionError("nao deveria chamar a API sem configuracao")
    monkeypatch.setattr(agenda, "_servico_google", proibido)
    agenda.gerar([req()])
    assert ics.exists()


class _Exec:
    def __init__(self, valor):
        self.valor = valor

    def execute(self):
        return self.valor


class _FakeEventos:
    def __init__(self):
        self.db: dict[str, dict] = {}
        self.chamadas: list[str] = []

    def list(self, calendarId, iCalUID, showDeleted=False):
        itens = [{"id": k, **v} for k, v in self.db.items() if v.get("iCalUID") == iCalUID]
        return _Exec({"items": itens})

    def insert(self, calendarId, body):
        self.chamadas.append("insert")
        novo = f"ev{len(self.db) + 1}"
        self.db[novo] = dict(body)
        return _Exec({"id": novo})

    def update(self, calendarId, eventId, body):
        self.chamadas.append("update")
        self.db[eventId] = dict(body)
        return _Exec({"id": eventId})


class _FakeServico:
    def __init__(self):
        self._ev = _FakeEventos()

    def events(self):
        return self._ev


def test_upsert_google_insere_depois_atualiza(ics, tmp_path, monkeypatch):
    token = tmp_path / "token.json"
    token.write_text("{}", encoding="utf-8")
    monkeypatch.setenv("GOOGLE_CALENDAR_ID", "agenda-teste@example.com")
    monkeypatch.setenv("GOOGLE_TOKEN_JSON", str(token))
    servico = _FakeServico()
    monkeypatch.setattr(agenda, "_servico_google", lambda caminho: servico)

    agenda.gerar([req()])
    agenda.gerar([req()])

    ev = servico._ev
    assert ev.chamadas == ["insert", "update"], "segunda rodada deve atualizar, nao duplicar"
    assert len(ev.db) == 1
    corpo = next(iter(ev.db.values()))
    assert corpo["iCalUID"] == "1234567890-exigencia@gerid-inss.local"
    assert corpo["start"] == {"date": "2026-12-20"} and corpo["end"] == {"date": "2026-12-21"}
    assert {o["minutes"] for o in corpo["reminders"]["overrides"]} == {4320, 1440}


def test_falha_google_nao_derruba_ics(ics, tmp_path, monkeypatch):
    token = tmp_path / "token.json"
    token.write_text("{}", encoding="utf-8")
    monkeypatch.setenv("GOOGLE_CALENDAR_ID", "agenda-teste@example.com")
    monkeypatch.setenv("GOOGLE_TOKEN_JSON", str(token))

    def quebrada(caminho):
        raise RuntimeError("credencial expirada")
    monkeypatch.setattr(agenda, "_servico_google", quebrada)

    assert agenda.gerar([req()]) == ics
    assert ics.exists()
