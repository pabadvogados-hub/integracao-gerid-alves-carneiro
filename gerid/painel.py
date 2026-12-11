"""Painel HTML (saida/painel.html) gerado a partir do banco local .dados/gerid.db.

O arquivo e autocontido (CSS e JS inline, sem CDN): abre direto no navegador.
Uso: python -m gerid.painel   (gera e abre)

Os dados vao embutidos como JSON dentro de <script type="application/json">, escapados
para nao fechar o bloco antes da hora. O banco e aberto so para leitura.
"""
from __future__ import annotations

import json
import sqlite3
import webbrowser
from datetime import date, datetime
from pathlib import Path

from . import config
from .modelos import Requerimento, ler_data
from .resumo import ROTULOS

CATEGORIAS_CARD = ("exigencia", "analise", "concedido", "indeferido")


def _quando(iso: str) -> str:
    """'2026-12-10T14:00:00' -> '10/12/2026 14:00' (ou o texto original se nao der)."""
    try:
        return datetime.fromisoformat(iso).strftime("%d/%m/%Y %H:%M")
    except (TypeError, ValueError):
        return iso or ""


def _aviso(dias: int | None) -> str:
    if dias is None:
        return ""
    if dias < 0:
        return "VENCIDA"
    if dias == 0:
        return "vence hoje"
    return f"faltam {dias} dia(s)"


def _ler_banco(caminho: Path):
    uri = caminho.resolve().as_uri() + "?mode=ro"
    con = sqlite3.connect(uri, uri=True)
    try:
        requerimentos = [json.loads(d) for (d,) in con.execute("SELECT dados FROM requerimentos ORDER BY protocolo")]
        ultima = con.execute("SELECT MAX(visto_ultimo) FROM requerimentos").fetchone()[0]
        historico = con.execute(
            "SELECT quando, protocolo, de, para FROM historico ORDER BY quando DESC, rowid DESC").fetchall()
    finally:
        con.close()
    return requerimentos, ultima, historico


def _montar_dados(caminho: Path, hoje: date) -> dict:
    brutos, ultima, historico = _ler_banco(caminho)
    reqs = [Requerimento(**b) for b in brutos]
    nomes = {r.protocolo: r.requerente for r in reqs}

    linhas = []
    for r in reqs:
        dias = r.dias_restantes(hoje)
        prazo = ler_data(r.prazo_calculado)
        urgente = r.categoria == "exigencia" and dias is not None and dias <= config.ALERTA_DIAS
        linhas.append({
            "protocolo": r.protocolo,
            "requerente": r.requerente,
            "servico": r.servico,
            "status": r.status,
            "categoria": r.categoria,
            "categoria_rotulo": ROTULOS.get(r.categoria, r.categoria),
            "prazo": r.prazo_calculado,
            "prazo_ord": prazo.isoformat() if prazo else "",
            "prazo_estimado": r.prazo_estimado,
            "dias": dias,
            "urgente": urgente,
            "aviso": _aviso(dias) if r.categoria == "exigencia" else "",
        })
    # mesma ordem do resumo: menor prazo primeiro, sem prazo por ultimo
    linhas.sort(key=lambda x: (x["dias"] is None, x["dias"] or 0, x["protocolo"]))

    contagem = {k: 0 for k in ROTULOS}
    for x in linhas:
        contagem[x["categoria"]] = contagem.get(x["categoria"], 0) + 1
    contagem["total"] = len(linhas)
    contagem["urgentes"] = sum(1 for x in linhas if x["urgente"])

    return {
        "gerado_em": datetime.now().strftime("%d/%m/%Y %H:%M"),
        "ultima_leitura": _quando(ultima) if ultima else "",
        "alerta_dias": config.ALERTA_DIAS,
        "rotulos": ROTULOS,
        "contagem": contagem,
        "requerimentos": linhas,
        "historico": [
            {"quando": _quando(q), "protocolo": p, "requerente": nomes.get(p, ""),
             "de": de or "", "para": para or ""}
            for (q, p, de, para) in historico
        ],
    }


def _json_seguro(obj) -> str:
    """JSON que pode ser colocado dentro de <script> sem fechar o bloco por engano."""
    texto = json.dumps(obj, ensure_ascii=False, sort_keys=True)
    return (texto.replace("</", "<\\/")
                 .replace("<!--", "<\\u0021--")
                 .replace(" ", "\\u2028")
                 .replace(" ", "\\u2029"))


def gerar(caminho_db=None, destino=None) -> Path:
    """Gera o painel HTML e devolve o caminho do arquivo.

    caminho_db: banco SQLite (padrao: .dados/gerid.db).
    destino: arquivo de saida (padrao: saida/painel.html).
    """
    caminho_db = Path(caminho_db) if caminho_db else config.ARQ_BANCO
    if not caminho_db.exists():
        raise FileNotFoundError(
            f"Banco nao encontrado: {caminho_db}. Rode antes: python -m gerid consultar")
    dados = _montar_dados(caminho_db, date.today())
    destino = Path(destino) if destino else config.PASTA_SAIDA / "painel.html"
    destino.parent.mkdir(parents=True, exist_ok=True)
    destino.write_text(TEMPLATE.replace("__DADOS__", _json_seguro(dados)), encoding="utf-8")
    return destino


def main() -> int:
    try:
        caminho = gerar()
    except FileNotFoundError as erro:
        print(erro)
        return 1
    print(f"Painel gerado: {caminho}")
    webbrowser.open(caminho.as_uri())
    return 0


TEMPLATE = r"""<!doctype html>
<html lang="pt-BR">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>Painel de requerimentos INSS</title>
<style>
:root {
  color-scheme: light dark;
  --fundo: #f5f5f2;
  --superficie: #ffffff;
  --texto: #1f1f1d;
  --suave: #62625c;
  --borda: #d9d9d2;
  --cabecalho: #ebebe6;
  --destaque: #9b2c2c;
  --destaque-fundo: #fbe9e7;
  --exigencia: #8a5a00;
  --concedido: #2f6b3a;
  --indeferido: #9b2c2c;
  --analise: #2d5a7b;
  --neutro: #55554f;
}
@media (prefers-color-scheme: dark) {
  :root:not([data-theme="light"]) {
    --fundo: #161615;
    --superficie: #1f1f1d;
    --texto: #ecebe6;
    --suave: #a7a69d;
    --borda: #3a3a36;
    --cabecalho: #282825;
    --destaque: #f08a80;
    --destaque-fundo: #3a1e1c;
    --exigencia: #e0b34a;
    --concedido: #7fc08a;
    --indeferido: #f08a80;
    --analise: #8fb8d8;
    --neutro: #b5b4ab;
  }
}
* { box-sizing: border-box; }
body {
  margin: 0;
  background: var(--fundo);
  color: var(--texto);
  font-family: "Segoe UI", system-ui, -apple-system, Arial, sans-serif;
  font-size: 15px;
  line-height: 1.45;
}
.pagina { max-width: 1200px; margin: 0 auto; padding: 16px; }
h1 { font-size: 1.5rem; margin: 0 0 4px; font-weight: 600; }
h2 { font-size: 1.1rem; margin: 28px 0 10px; font-weight: 600; }
.suave { color: var(--suave); font-size: 0.9rem; }
.meta { margin: 0; color: var(--suave); font-size: 0.9rem; }
.cards {
  display: grid;
  grid-template-columns: repeat(auto-fit, minmax(150px, 1fr));
  gap: 12px;
  margin-top: 16px;
}
.card {
  background: var(--superficie);
  border: 1px solid var(--borda);
  border-radius: 8px;
  padding: 12px 14px;
  text-align: left;
  color: inherit;
  font: inherit;
  cursor: pointer;
  display: flex;
  flex-direction: column;
  gap: 2px;
}
.card .n { font-size: 1.7rem; font-weight: 600; font-variant-numeric: tabular-nums; }
.card .t { color: var(--suave); font-size: 0.85rem; }
.card[aria-pressed="true"] { outline: 2px solid var(--texto); outline-offset: -2px; }
.card.card-urgente .n { color: var(--destaque); }
.urgentes {
  margin-top: 20px;
  background: var(--destaque-fundo);
  border-left: 4px solid var(--destaque);
  border-radius: 6px;
  padding: 10px 16px 12px;
}
.urgentes h2 { margin-top: 4px; color: var(--destaque); }
.urgentes ul { margin: 0; padding-left: 18px; }
.urgentes li { margin: 4px 0; }
.barra {
  display: flex;
  flex-wrap: wrap;
  gap: 12px;
  align-items: center;
  margin-bottom: 10px;
}
.campo { display: flex; gap: 6px; align-items: center; font-size: 0.9rem; color: var(--suave); }
input[type="search"], select {
  font: inherit;
  color: var(--texto);
  background: var(--superficie);
  border: 1px solid var(--borda);
  border-radius: 6px;
  padding: 6px 8px;
  min-width: 0;
}
input[type="search"] { width: 260px; max-width: 100%; }
.tabela-wrap {
  overflow-x: auto;
  background: var(--superficie);
  border: 1px solid var(--borda);
  border-radius: 8px;
}
table { width: 100%; border-collapse: collapse; }
th, td {
  text-align: left;
  padding: 8px 10px;
  border-bottom: 1px solid var(--borda);
  vertical-align: top;
  white-space: nowrap;
}
td.quebra { white-space: normal; }
thead th { background: var(--cabecalho); font-weight: 600; font-size: 0.85rem; }
th button {
  all: unset;
  cursor: pointer;
  font: inherit;
  color: inherit;
}
th button:focus-visible { outline: 2px solid var(--analise); outline-offset: 2px; }
th[aria-sort="ascending"] button::after { content: " \25B2"; font-size: 0.7em; }
th[aria-sort="descending"] button::after { content: " \25BC"; font-size: 0.7em; }
tbody tr.urgente td { background: var(--destaque-fundo); }
tbody tr.urgente td:first-child { font-weight: 600; }
.badge {
  display: inline-block;
  padding: 1px 8px;
  border-radius: 999px;
  border: 1px solid currentColor;
  font-size: 0.8rem;
  white-space: nowrap;
}
.b-exigencia { color: var(--exigencia); }
.b-analise { color: var(--analise); }
.b-concedido { color: var(--concedido); }
.b-indeferido { color: var(--indeferido); }
.b-cancelado, .b-concluido, .b-outro, .b-desconhecido { color: var(--neutro); }
.aviso { font-size: 0.85rem; color: var(--destaque); }
.estimado { font-size: 0.8rem; color: var(--suave); }
.vazio { color: var(--suave); padding: 12px 2px; margin: 0; }
ol.linha {
  list-style: none;
  margin: 0;
  padding: 0 0 0 4px;
  border-left: 2px solid var(--borda);
}
ol.linha li { position: relative; padding: 0 0 14px 18px; }
ol.linha li::before {
  content: "";
  position: absolute;
  left: -6px;
  top: 5px;
  width: 10px;
  height: 10px;
  border-radius: 50%;
  background: var(--analise);
}
ol.linha .quando { color: var(--suave); font-size: 0.85rem; font-variant-numeric: tabular-nums; }
.rodape { margin-top: 32px; color: var(--suave); font-size: 0.85rem; border-top: 1px solid var(--borda); padding-top: 12px; }
@media (max-width: 640px) {
  .pagina { padding: 12px; }
  h1 { font-size: 1.3rem; }
  input[type="search"] { width: 100%; }
  .barra { flex-direction: column; align-items: stretch; }
  .campo select { flex: 1; }
  .oculta-sm { display: none; }
  .cards { grid-template-columns: repeat(2, 1fr); }
}
</style>
</head>
<body>
<main class="pagina">
  <header>
    <h1>Painel de requerimentos INSS</h1>
    <p class="meta" id="meta"></p>
  </header>

  <section aria-label="Resumo" class="cards" id="cards"></section>

  <section class="urgentes" id="bloco-urgentes" hidden aria-labelledby="t-urgentes">
    <h2 id="t-urgentes">Urgentes</h2>
    <ul id="lista-urgentes"></ul>
  </section>

  <section aria-labelledby="t-req">
    <h2 id="t-req">Requerimentos</h2>
    <div class="barra">
      <label class="campo">Buscar
        <input type="search" id="busca" placeholder="Protocolo, nome ou servico">
      </label>
      <label class="campo">Mostrar
        <select id="filtro"></select>
      </label>
      <span class="suave" id="contador"></span>
    </div>
    <div class="tabela-wrap">
      <table>
        <thead><tr id="cabecalho"></tr></thead>
        <tbody id="corpo"></tbody>
      </table>
    </div>
    <p class="vazio" id="vazio" hidden>Nenhum requerimento encontrado.</p>
  </section>

  <section aria-labelledby="t-linha">
    <h2 id="t-linha">Linha do tempo das mudancas</h2>
    <ol class="linha" id="linha"></ol>
    <p class="vazio" id="linha-vazia" hidden>Nenhuma mudanca de status registrada ate agora.</p>
  </section>

  <footer class="rodape">
    Leitura automatica. O robo nao protocola nem cumpre exigencia: tudo passa pela equipe.
    Este arquivo contem dados pessoais: nao publicar nem enviar a terceiros.
  </footer>
</main>

<script id="dados" type="application/json">__DADOS__</script>
<script>
(function () {
  "use strict";

  var D = JSON.parse(document.getElementById("dados").textContent);

  var COLUNAS = [
    { chave: "protocolo", titulo: "Protocolo", tipo: "texto" },
    { chave: "requerente", titulo: "Requerente", tipo: "texto" },
    { chave: "servico", titulo: "Serviço", tipo: "texto", classe: "oculta-sm" },
    { chave: "status", titulo: "Status no GERID", tipo: "texto" },
    { chave: "categoria_rotulo", titulo: "Situação", tipo: "texto" },
    { chave: "prazo_ord", titulo: "Prazo", tipo: "data" },
    { chave: "dias", titulo: "Dias", tipo: "num" }
  ];

  var CARDS = [
    { chave: "", rotulo: "Total", valor: D.contagem.total },
    { chave: "exigencia", rotulo: "Em exigência", valor: D.contagem.exigencia, classe: "" },
    { chave: "urgente", rotulo: "Urgentes", valor: D.contagem.urgentes, classe: "card-urgente" },
    { chave: "concedido", rotulo: "Concedidos", valor: D.contagem.concedido },
    { chave: "indeferido", rotulo: "Indeferidos", valor: D.contagem.indeferido },
    { chave: "analise", rotulo: "Em análise", valor: D.contagem.analise }
  ];

  var estado = { busca: "", filtro: "", coluna: "dias", direcao: 1 };

  var $ = function (id) { return document.getElementById(id); };

  function el(tag, texto, classe) {
    var n = document.createElement(tag);
    if (texto !== null && texto !== undefined) n.textContent = texto;
    if (classe) n.className = classe;
    return n;
  }

  function norm(s) {
    return String(s === null || s === undefined ? "" : s)
      .normalize("NFD").replace(/[̀-ͯ]/g, "").toLowerCase().trim();
  }

  function filtrar(lista) {
    var b = norm(estado.busca);
    return lista.filter(function (r) {
      if (estado.filtro === "urgente" && !r.urgente) return false;
      if (estado.filtro && estado.filtro !== "urgente" && r.categoria !== estado.filtro) return false;
      if (b) {
        var texto = norm([r.protocolo, r.requerente, r.servico, r.status, r.categoria_rotulo].join(" "));
        return texto.indexOf(b) !== -1;
      }
      return true;
    });
  }

  function vazio(v) { return v === null || v === undefined || v === ""; }

  function comparar(a, b, col) {
    var x = a[col.chave], y = b[col.chave];
    var vx = vazio(x), vy = vazio(y);
    // vazios sempre no fim, independentemente da direcao
    if (vx || vy) return vx === vy ? 0 : (vx ? 1 : -1);
    var c;
    if (col.tipo === "num") c = x - y;
    else if (col.tipo === "data") c = x < y ? -1 : (x > y ? 1 : 0);
    else c = String(x).localeCompare(String(y), "pt-BR", { sensitivity: "base", numeric: true });
    return c * estado.direcao;
  }

  function ordenar(lista) {
    var col = COLUNAS.filter(function (c) { return c.chave === estado.coluna; })[0] || COLUNAS[6];
    return lista.slice().sort(function (a, b) {
      return comparar(a, b, col) || (a.protocolo < b.protocolo ? -1 : (a.protocolo > b.protocolo ? 1 : 0));
    });
  }

  function renderMeta() {
    var partes = [];
    partes.push("Última leitura: " + (D.ultima_leitura || "nenhuma"));
    partes.push("Painel gerado em " + D.gerado_em);
    partes.push("Alerta: exigências com até " + D.alerta_dias + " dia(s) do prazo");
    $("meta").textContent = partes.join("  ·  ");
  }

  function renderCards() {
    var box = $("cards");
    box.textContent = "";
    CARDS.forEach(function (c) {
      var b = el("button", null, "card" + (c.classe ? " " + c.classe : ""));
      b.type = "button";
      b.setAttribute("aria-pressed", String(estado.filtro === c.chave));
      b.appendChild(el("span", String(c.valor), "n"));
      b.appendChild(el("span", c.rotulo, "t"));
      b.addEventListener("click", function () {
        estado.filtro = c.chave;
        sincronizarFiltro();
        renderTudo();
      });
      box.appendChild(b);
    });
  }

  function renderUrgentes() {
    var urg = D.requerimentos.filter(function (r) { return r.urgente; });
    $("bloco-urgentes").hidden = urg.length === 0;
    var ul = $("lista-urgentes");
    ul.textContent = "";
    urg.forEach(function (r) {
      var txt = r.protocolo + " – " + (r.requerente || "-") + " – " + (r.servico || "-") +
        " – prazo " + (r.prazo || "?") + (r.prazo_estimado ? " (estimado)" : "") + " – " + r.aviso;
      ul.appendChild(el("li", txt));
    });
  }

  function montarCabecalho() {
    var tr = $("cabecalho");
    tr.textContent = "";
    COLUNAS.forEach(function (c) {
      var th = el("th", null, c.classe || "");
      th.setAttribute("scope", "col");
      th.dataset.chave = c.chave;
      var b = el("button", c.titulo);
      b.type = "button";
      b.title = "Ordenar por " + c.titulo.toLowerCase();
      b.addEventListener("click", function () {
        if (estado.coluna === c.chave) estado.direcao = -estado.direcao;
        else { estado.coluna = c.chave; estado.direcao = 1; }
        renderTudo();
      });
      th.appendChild(b);
      tr.appendChild(th);
    });
  }

  function atualizarCabecalho() {
    Array.prototype.forEach.call($("cabecalho").children, function (th) {
      var ativo = th.dataset.chave === estado.coluna;
      th.setAttribute("aria-sort", ativo ? (estado.direcao === 1 ? "ascending" : "descending") : "none");
    });
  }

  function renderTabela() {
    var corpo = $("corpo");
    var lista = ordenar(filtrar(D.requerimentos));
    corpo.textContent = "";
    lista.forEach(function (r) {
      var tr = el("tr", null, r.urgente ? "urgente" : "");

      tr.appendChild(el("td", r.protocolo));
      tr.appendChild(el("td", r.requerente || "-", "quebra"));
      tr.appendChild(el("td", r.servico || "-", "quebra oculta-sm"));
      tr.appendChild(el("td", r.status || "-"));

      var tdSit = el("td");
      tdSit.appendChild(el("span", r.categoria_rotulo, "badge b-" + r.categoria));
      tr.appendChild(tdSit);

      var tdPrazo = el("td");
      tdPrazo.appendChild(document.createTextNode(r.prazo || "-"));
      if (r.prazo_estimado) tdPrazo.appendChild(el("div", "estimado", "estimado"));
      tr.appendChild(tdPrazo);

      var tdDias = el("td");
      tdDias.appendChild(document.createTextNode(r.dias === null ? "-" : String(r.dias)));
      if (r.aviso) tdDias.appendChild(el("div", r.aviso, "aviso"));
      tr.appendChild(tdDias);

      corpo.appendChild(tr);
    });
    $("contador").textContent = lista.length + " de " + D.requerimentos.length + " requerimento(s)";
    $("vazio").hidden = lista.length > 0;
    atualizarCabecalho();
  }

  function renderLinha() {
    var ol = $("linha");
    ol.textContent = "";
    D.historico.forEach(function (h) {
      var li = el("li");
      li.appendChild(el("div", h.quando, "quando"));
      var titulo = el("div");
      titulo.appendChild(el("strong", h.protocolo));
      titulo.appendChild(document.createTextNode(" – " + (h.requerente || "-")));
      li.appendChild(titulo);
      li.appendChild(el("div", "De " + (h.de || "-") + " para " + (h.para || "-"), "suave"));
      ol.appendChild(li);
    });
    $("linha-vazia").hidden = D.historico.length > 0;
  }

  function sincronizarFiltro() {
    $("filtro").value = estado.filtro;
  }

  function montarFiltro() {
    var sel = $("filtro");
    var opcoes = [["", "Todos"], ["urgente", "Urgentes"]];
    Object.keys(D.rotulos).forEach(function (k) { opcoes.push([k, D.rotulos[k]]); });
    opcoes.forEach(function (o) {
      var op = el("option", o[1]);
      op.value = o[0];
      sel.appendChild(op);
    });
    sel.addEventListener("change", function () {
      estado.filtro = sel.value;
      renderTudo();
    });
  }

  function renderTudo() {
    sincronizarFiltro();
    renderCards();
    renderTabela();
  }

  function iniciar() {
    renderMeta();
    montarFiltro();
    montarCabecalho();
    $("busca").addEventListener("input", function (e) {
      estado.busca = e.target.value;
      renderTabela();
    });
    renderUrgentes();
    renderLinha();
    renderTudo();
  }

  iniciar();
})();
</script>
</body>
</html>
"""


if __name__ == "__main__":
    raise SystemExit(main())
