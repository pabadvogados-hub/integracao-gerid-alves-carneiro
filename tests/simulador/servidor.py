"""Simulador OFFLINE do GERID/INSS para teste de ponta a ponta.

Todos os dados sao FICTICIOS (nomes, protocolos e textos). Nada aqui fala com o INSS.

Rotas:
  GET  /requerimentos?pagina=N          lista paginada (3 paginas, tabela + "Detalhar" + "Próxima")
  GET  /requerimento/<protocolo>        detalhe: exigencia + "Baixar comunicação" + "Cumprir Exigência"
  GET  /requerimento/<protocolo>/doc/X  PDF minimo com Content-Disposition: attachment
  POST /requerimento/<protocolo>/cumprir  NAO deveria chegar (a trava do robo bloqueia). Se chegar,
                                          registra protocolou=True e guarda em cumprir_recebidos.
  POST /api/gerid/sincronizar           recebe o lote do robo (guardado em lotes)

Uso:
  sim = SimuladorGerid().iniciar()
  ...
  sim.parar()
"""
from __future__ import annotations

import html
import json
import re
import threading
import urllib.parse
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

PAGINA_TAMANHO = 4

# Dados ficticios. "exigencia" = texto da exigencia (None = sem exigencia em aberto).
REQUERIMENTOS_INICIAIS = [
    {"protocolo": "2026100001", "servico": "Aposentadoria por Idade Rural", "requerente": "MARIA EXEMPLO DA SILVA",
     "situacao": "Exigência", "entrada": "15/09/2026", "prazo": "05/01/2027",
     "exigencia": "Apresentar certidao ficticia de exercicio rural no prazo informado."},
    {"protocolo": "2026100002", "servico": "Salário-Maternidade", "requerente": "JOAO EXEMPLO DE SOUZA",
     "situacao": "Pendente de cumprimento de exigência", "entrada": "02/10/2026", "prazo": "20/12/2026",
     "exigencia": "Complementar o CNIS com contribuicoes ficticias."},
    {"protocolo": "2026100003", "servico": "BPC/LOAS", "requerente": "ANA EXEMPLO",
     "situacao": "Em análise", "entrada": "20/11/2026", "prazo": "", "exigencia": None},
    {"protocolo": "2026100004", "servico": "Auxílio por Incapacidade", "requerente": "JOSE EXEMPLO",
     "situacao": "Concluída - Indeferida", "entrada": "01/08/2026", "prazo": "", "exigencia": None},
    {"protocolo": "2026100005", "servico": "Aposentadoria por Idade Rural", "requerente": "PEDRO EXEMPLO",
     "situacao": "Exigência", "entrada": "10/10/2026", "prazo": "", "exigencia": "Juntar declaracao ficticia de atividade rural."},
    {"protocolo": "2026100006", "servico": "Pensão por Morte", "requerente": "LUCIA EXEMPLO",
     "situacao": "Concluída - Deferida", "entrada": "03/06/2026", "prazo": "", "exigencia": None},
    {"protocolo": "2026100007", "servico": "Auxílio-Doença", "requerente": "CARLOS EXEMPLO",
     "situacao": "Cancelada", "entrada": "12/05/2026", "prazo": "", "exigencia": None},
    {"protocolo": "2026100008", "servico": "BPC/LOAS", "requerente": "ROSA EXEMPLO",
     "situacao": "Em análise", "entrada": "01/12/2026", "prazo": "", "exigencia": None},
    {"protocolo": "2026100009", "servico": "Salário-Maternidade", "requerente": "PAULA EXEMPLO",
     "situacao": "Exigência", "entrada": "25/11/2026", "prazo": "28/12/2026",
     "exigencia": "Apresentar atestado ficticio de afastamento."},
    {"protocolo": "2026100010", "servico": "Aposentadoria por Tempo de Contribuição", "requerente": "ANTONIO EXEMPLO",
     "situacao": "Concluída - Deferida", "entrada": "14/04/2026", "prazo": "", "exigencia": None},
    {"protocolo": "2026100011", "servico": "Auxílio por Incapacidade", "requerente": "MARCOS EXEMPLO",
     "situacao": "Exigência", "entrada": "01/12/2026", "prazo": "", "exigencia": "Anexar laudo medico ficticio."},
]

# Documentos que a tela oferece por situacao: (texto do botao, tipo do doc)
DOCS_POR_SITUACAO = {
    "Exigência": [("Baixar comunicação", "comunicacao")],
    "Pendente de cumprimento de exigência": [("Baixar comunicação", "comunicacao")],
    "Concluída - Deferida": [("Baixar comunicação", "comunicacao"), ("Baixar carta de concessão", "carta")],
    "Concluída - Indeferida": [("Baixar comunicação", "comunicacao"), ("Baixar carta de indeferimento", "carta")],
    "Em análise": [("Baixar comunicação", "comunicacao")],
    "Cancelada": [("Baixar comunicação", "comunicacao")],
}

_NOME_DOC = {"comunicacao": "comunicacao", "carta": "carta"}


class _Handler(BaseHTTPRequestHandler):
    server: "_Servidor"

    def log_message(self, formato, *args):  # silencia o log padrao
        pass

    @property
    def sim(self) -> "SimuladorGerid":
        return self.server.simulador

    def _enviar(self, codigo: int, tipo: str, corpo: bytes, cabecalhos: dict | None = None) -> None:
        self.send_response(codigo)
        self.send_header("Content-Type", tipo)
        self.send_header("Content-Length", str(len(corpo)))
        for k, v in (cabecalhos or {}).items():
            self.send_header(k, v)
        self.end_headers()
        self.wfile.write(corpo)

    def do_GET(self):
        url = urllib.parse.urlsplit(self.path)
        self.sim._registrar("GET", url.path)
        if url.path == "/requerimentos":
            qs = urllib.parse.parse_qs(url.query)
            try:
                pagina = max(1, int(qs.get("pagina", ["1"])[0]))
            except ValueError:
                pagina = 1
            return self._enviar(200, "text/html; charset=utf-8", self.sim.html_lista(pagina).encode("utf-8"))
        m = re.fullmatch(r"/requerimento/(\d+)", url.path)
        if m:
            html_det = self.sim.html_detalhe(m.group(1))
            if html_det is None:
                return self._enviar(404, "text/plain; charset=utf-8", b"Nao encontrado")
            return self._enviar(200, "text/html; charset=utf-8", html_det.encode("utf-8"))
        m = re.fullmatch(r"/requerimento/(\d+)/doc/(comunicacao|carta)", url.path)
        if m:
            prot, tipo = m.group(1), m.group(2)
            if not self.sim.existe(prot):
                return self._enviar(404, "text/plain; charset=utf-8", b"Nao encontrado")
            nome = f"{_NOME_DOC[tipo]}_{prot}.pdf"
            pdf = (f"%PDF-1.4\n% DOCUMENTO FICTICIO DO SIMULADOR - {nome}\n"
                   "1 0 obj << /Type /Catalog >> endobj\n%%EOF\n").encode("latin-1")
            return self._enviar(200, "application/pdf", pdf,
                                {"Content-Disposition": f'attachment; filename="{nome}"'})
        return self._enviar(404, "text/plain; charset=utf-8", b"Nao encontrado")

    def do_POST(self):
        path = urllib.parse.urlsplit(self.path).path
        tamanho = int(self.headers.get("Content-Length") or 0)
        corpo = self.rfile.read(tamanho) if tamanho else b""
        self.sim._registrar("POST", path)
        m = re.fullmatch(r"/requerimento/(\d+)/cumprir", path)
        if m:
            self.sim._cumprir(m.group(1))
            return self._enviar(200, "text/html; charset=utf-8",
                                "<p>Protocolado (simulado)</p>".encode("utf-8"))
        if path == "/api/gerid/sincronizar":
            try:
                lote = json.loads(corpo.decode("utf-8"))
            except ValueError:
                self.sim._lote_invalido(corpo)
                return self._enviar(400, "application/json", b'{"ok": false, "erro": "json invalido"}')
            n = self.sim._receber_lote(lote)
            resposta = json.dumps({"ok": True, "recebidos": n}).encode("utf-8")
            return self._enviar(200, "application/json", resposta)
        return self._enviar(404, "text/plain; charset=utf-8", b"Nao encontrado")


class _Servidor(ThreadingHTTPServer):
    daemon_threads = True
    allow_reuse_address = True


class SimuladorGerid:
    """Servidor HTTP em thread, em porta livre, com estado mutavel (para testar a 2a rodada)."""

    def __init__(self) -> None:
        self._trava = threading.Lock()
        self._reqs = [dict(r) for r in REQUERIMENTOS_INICIAIS]
        self.requisicoes: list[tuple[str, str]] = []   # (metodo, caminho) de tudo que chegou
        self.cumprir_recebidos: list[str] = []         # protocolos que receberam POST de cumprir (deve ficar [])
        self.protocolou: dict[str, bool] = {}
        self.lotes: list[dict] = []
        self.lotes_invalidos: list[bytes] = []
        self._servidor: _Servidor | None = None
        self._thread: threading.Thread | None = None
        self.url_base = ""

    # ---- ciclo de vida -------------------------------------------------
    def iniciar(self) -> "SimuladorGerid":
        self._servidor = _Servidor(("127.0.0.1", 0), _Handler)
        self._servidor.simulador = self
        porta = self._servidor.server_address[1]
        self.url_base = f"http://127.0.0.1:{porta}"
        self._thread = threading.Thread(target=self._servidor.serve_forever, daemon=True)
        self._thread.start()
        return self

    def parar(self) -> None:
        if self._servidor:
            self._servidor.shutdown()
            self._servidor.server_close()
            self._servidor = None

    @property
    def url_lista(self) -> str:
        return f"{self.url_base}/requerimentos"

    @property
    def url_sincronizar(self) -> str:
        return f"{self.url_base}/api/gerid/sincronizar"

    # ---- controle do cenario (usado pelos testes) ----------------------
    def mudar_situacao(self, protocolo: str, situacao: str, prazo: str | None = None) -> None:
        with self._trava:
            for r in self._reqs:
                if r["protocolo"] == protocolo:
                    r["situacao"] = situacao
                    if prazo is not None:
                        r["prazo"] = prazo
                    return
        raise KeyError(protocolo)

    def remover(self, protocolo: str) -> None:
        with self._trava:
            self._reqs = [r for r in self._reqs if r["protocolo"] != protocolo]

    def protocolos(self) -> list[str]:
        with self._trava:
            return [r["protocolo"] for r in self._reqs]

    def existe(self, protocolo: str) -> bool:
        with self._trava:
            return any(r["protocolo"] == protocolo for r in self._reqs)

    def posts(self) -> list[str]:
        return [c for m, c in self.requisicoes if m == "POST"]

    def downloads(self) -> list[str]:
        return [c for m, c in self.requisicoes if m == "GET" and "/doc/" in c]

    # ---- chamados pelo handler ----------------------------------------
    def _registrar(self, metodo: str, caminho: str) -> None:
        with self._trava:
            self.requisicoes.append((metodo, caminho))

    def _cumprir(self, protocolo: str) -> None:
        with self._trava:
            self.cumprir_recebidos.append(protocolo)
            self.protocolou[protocolo] = True

    def _receber_lote(self, lote: dict) -> int:
        with self._trava:
            self.lotes.append(lote)
        return len(lote.get("requerimentos", []))

    def _lote_invalido(self, corpo: bytes) -> None:
        with self._trava:
            self.lotes_invalidos.append(corpo)

    # ---- HTML ------------------------------------------------------------
    def html_lista(self, pagina: int) -> str:
        with self._trava:
            reqs = list(self._reqs)
        total_paginas = max(1, -(-len(reqs) // PAGINA_TAMANHO))
        pagina = min(pagina, total_paginas)
        inicio = (pagina - 1) * PAGINA_TAMANHO
        linhas = []
        for r in reqs[inicio:inicio + PAGINA_TAMANHO]:
            prot = html.escape(r["protocolo"])
            linhas.append(
                "<tr>"
                f"<td>{prot}</td>"
                f"<td>{html.escape(r['servico'])}</td>"
                f"<td>{html.escape(r['requerente'])}</td>"
                f"<td>{html.escape(r['situacao'])}</td>"
                f"<td>{html.escape(r['entrada'])}</td>"
                f"<td>{html.escape(r['prazo'])}</td>"
                f'<td><a href="/requerimento/{prot}">Detalhar</a></td>'
                "</tr>"
            )
        proxima = ""
        if pagina < total_paginas:
            proxima = (f'<a href="/requerimentos?pagina={pagina + 1}" aria-label="Próxima página">'
                       "Próxima</a>")
        return (
            "<!doctype html><html lang=\"pt-BR\"><head><meta charset=\"utf-8\">"
            "<title>GERID (simulado) - Requerimentos</title></head><body>"
            "<h1>Requerimentos - simulador com dados ficticios</h1>"
            "<table><thead><tr>"
            "<th>Protocolo</th><th>Serviço</th><th>Requerente</th><th>Situação</th>"
            "<th>Data de Entrada</th><th>Prazo</th><th></th>"
            "</tr></thead><tbody>" + "".join(linhas) + "</tbody></table>"
            f"<nav><span>Página {pagina} de {total_paginas}</span> {proxima}</nav>"
            "</body></html>"
        )

    def html_detalhe(self, protocolo: str) -> str | None:
        with self._trava:
            r = next((x for x in self._reqs if x["protocolo"] == protocolo), None)
        if r is None:
            return None
        prot = html.escape(protocolo)
        botoes = []
        for texto, tipo in DOCS_POR_SITUACAO.get(r["situacao"], []):
            botoes.append(f'<a class="btn" href="/requerimento/{prot}/doc/{tipo}">{html.escape(texto)}</a>')
        if r["exigencia"]:
            botoes.append(
                f'<form method="post" action="/requerimento/{prot}/cumprir">'
                '<button type="submit">Cumprir Exigência</button></form>')
            bloco_exig = f"<h2>Exigência</h2><p>{html.escape(r['exigencia'])}</p>"
        else:
            bloco_exig = "<p>Sem exigência em aberto.</p>"
        return (
            "<!doctype html><html lang=\"pt-BR\"><head><meta charset=\"utf-8\">"
            f"<title>Requerimento {prot}</title></head><body>"
            f"<h1>Requerimento {prot}</h1>"
            f"<dl><dt>Serviço</dt><dd>{html.escape(r['servico'])}</dd>"
            f"<dt>Requerente</dt><dd>{html.escape(r['requerente'])}</dd>"
            f"<dt>Situação</dt><dd>{html.escape(r['situacao'])}</dd></dl>"
            f"{bloco_exig}"
            f"<div class=\"acoes\">{''.join(botoes)}</div>"
            '<p><a href="/requerimentos">Voltar à lista</a></p>'
            "</body></html>"
        )
