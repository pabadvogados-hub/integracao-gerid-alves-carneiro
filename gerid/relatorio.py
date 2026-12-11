"""Relatorio gerencial semanal/mensal para a Dra. Fabiana (Markdown + CSV).

Le so o banco local (.dados/gerid.db, aberto em modo somente leitura). Nao acessa o GERID.

Uso:
    python -m gerid.relatorio --mes 2026-12
    python -m gerid.relatorio --semana [--fim 2026-12-11]

Saidas (saida/):
    relatorio_AAAA-MM.md / .csv                  (mensal)
    relatorio_semana_AAAA-MM-DD.md / .csv        (semanal: 7 dias terminando em --fim)

Convencoes:
- Entrada: data_entrada do GERID; sem ela, a primeira leitura do robo (visto_primeiro).
- Decisao / exigencia com data exata: momento da mudanca no historico. Quando o robo viu o
  requerimento ja decidido/em exigencia na primeira leitura, a data e a da primeira leitura
  (aproximada): entra nas contagens, mas nao no tempo medio.
- Exigencia "cumprida": saiu do status de exigencia (proxy; confirmar no GERID).
- Prazo da exigencia: prazo da tela; se ausente, entrada da exigencia + PRAZO_EXIGENCIA_DIAS (estimado).
- Parados: requerimentos ainda abertos sem mudanca de status ha mais de 45 / 90 dias.
  Sao apenas candidatos para analise da advogada (nao e recomendacao de mandado).
"""
from __future__ import annotations

import argparse
import csv
import json
import sqlite3
import statistics
from collections import defaultdict
from dataclasses import dataclass, field
from datetime import date, datetime, time, timedelta
from pathlib import Path

from . import config
from .modelos import classificar_status, ler_data

ABERTAS = ("analise", "exigencia", "outro", "desconhecido")
DECIDIDAS = ("concedido", "indeferido")
LIMITE_PARADO = 45
LIMITE_PARADO_LONGO = 90
MESES = ["janeiro", "fevereiro", "marco", "abril", "maio", "junho", "julho",
         "agosto", "setembro", "outubro", "novembro", "dezembro"]
CAMPOS_CSV = ["secao", "protocolo", "servico", "categoria", "data_entrada", "data_evento",
              "prazo", "situacao", "dias_sem_mudanca", "observacao"]


@dataclass
class Evento:
    momento: datetime
    categoria: str
    origem: str  # "historico" | "primeira_leitura" | "inicio" (estado anterior ao 1o registro)


@dataclass
class Caso:
    protocolo: str
    servico: str
    categoria_atual: str
    entrada: date | None
    primeira_leitura: datetime | None
    prazo_tela: date | None
    eventos: list[Evento] = field(default_factory=list)

    @property
    def entrada_ref(self) -> date | None:
        if self.entrada:
            return self.entrada
        return self.primeira_leitura.date() if self.primeira_leitura else None


def _dt(valor) -> datetime | None:
    if not valor:
        return None
    try:
        return datetime.fromisoformat(str(valor))
    except ValueError:
        return None


def _abrir(caminho_db) -> sqlite3.Connection | None:
    """Abre o banco em modo somente leitura. Se nao existir, nao cria nada."""
    caminho = Path(caminho_db) if caminho_db else config.ARQ_BANCO
    if not caminho.exists():
        return None
    return sqlite3.connect(f"{caminho.resolve().as_uri()}?mode=ro", uri=True)


def _carregar(caminho_db, telas: dict) -> list[Caso]:
    con = _abrir(caminho_db)
    if con is None:
        return []
    regras = telas.get("status", {})
    try:
        reqs = con.execute("SELECT protocolo, dados, categoria, visto_primeiro FROM requerimentos").fetchall()
        historico: dict[str, list] = defaultdict(list)
        for quando, protocolo, de, para in con.execute(
                "SELECT quando, protocolo, de, para FROM historico ORDER BY quando"):
            q = _dt(quando)
            if q:
                historico[protocolo].append((q, de or "", para or ""))
    except sqlite3.OperationalError:
        return []
    finally:
        con.close()

    casos = []
    for protocolo, dados_txt, categoria, visto in reqs:
        try:
            d = json.loads(dados_txt or "{}")
        except json.JSONDecodeError:
            d = {}
        entrada = ler_data(d.get("data_entrada"))
        primeira = _dt(visto)
        caso = Caso(
            protocolo=protocolo,
            servico=(d.get("servico") or "").strip() or "(sem servico)",
            categoria_atual=categoria or "desconhecido",
            entrada=entrada,
            primeira_leitura=primeira,
            prazo_tela=ler_data(d.get("prazo")) or ler_data(d.get("prazo_calculado")),
        )
        hist = historico.get(protocolo, [])
        if hist:
            ancoras = [x for x in (datetime.combine(entrada, time.min) if entrada else None, primeira) if x]
            inicio = min([hist[0][0], *ancoras])
            caso.eventos.append(Evento(inicio, classificar_status(hist[0][1], regras), "inicio"))
            for q, _de, para in hist:
                caso.eventos.append(Evento(q, classificar_status(para, regras), "historico"))
        else:
            momento = primeira or (datetime.combine(entrada, time.min) if entrada else datetime.min)
            caso.eventos.append(Evento(momento, caso.categoria_atual, "primeira_leitura"))
        casos.append(caso)
    return casos


def _estado_em(caso: Caso, t: datetime) -> Evento | None:
    atual = None
    for ev in caso.eventos:
        if ev.momento < t:
            atual = ev
        else:
            break
    return atual


def _analisar(casos: list[Caso], ini: date, fim: date, agora: datetime | None) -> dict:
    ini_dt = datetime.combine(ini, time.min)
    fim_dt = datetime.combine(fim + timedelta(days=1), time.min)
    ref = min(fim_dt, agora or datetime.now())
    prazo_dias = config.PRAZO_EXIGENCIA_DIAS

    novos = [c for c in casos if c.entrada_ref and ini <= c.entrada_ref <= fim]

    decisoes, exigencias = [], []
    for c in casos:
        for i, ev in enumerate(c.eventos):
            if ev.origem == "inicio":
                continue
            if i > 0 and c.eventos[i - 1].categoria == ev.categoria:
                continue
            if not (ini_dt <= ev.momento < fim_dt):
                continue
            if ev.categoria in DECIDIDAS:
                decisoes.append((c, ev))
            elif ev.categoria == "exigencia":
                exigencias.append((c, i, ev))

    # exigencias: prazo e situacao
    episodios = []
    for c, i, ev in exigencias:
        saida = None
        for ev2 in c.eventos[i + 1:]:
            if ev2.momento >= ref:
                break
            if ev2.categoria != "exigencia":
                saida = ev2
                break
        if c.prazo_tela and c.prazo_tela >= ev.momento.date():
            prazo, origem_prazo = c.prazo_tela, "tela"
        else:
            prazo, origem_prazo = ev.momento.date() + timedelta(days=prazo_dias), "estimado"
        if saida:
            situacao = "cumprida_no_prazo" if saida.momento.date() <= prazo else "cumprida_fora_do_prazo"
        else:
            situacao = "vencida_em_aberto" if prazo < ref.date() else "em_aberto"
        episodios.append({"caso": c, "inicio": ev.momento, "saida": saida.momento if saida else None,
                          "prazo": prazo, "origem_prazo": origem_prazo, "situacao": situacao,
                          "aproximado": ev.origem != "historico"})

    # tempo entre entrada e decisao (so decisoes com data exata do historico)
    tempos, decisoes_aproximadas = [], 0
    for c, ev in decisoes:
        if ev.origem != "historico":
            decisoes_aproximadas += 1
            continue
        if c.entrada_ref is None:
            continue
        dias = (ev.momento.date() - c.entrada_ref).days
        if dias >= 0:
            tempos.append(dias)

    # parados: estado no fim do periodo (ou agora, se o periodo ainda nao acabou)
    parados = []
    for c in casos:
        if not c.entrada_ref or c.entrada_ref > ref.date():
            continue
        est = _estado_em(c, ref)
        if est is None or est.categoria not in ABERTAS:
            continue
        dias = (ref.date() - est.momento.date()).days
        if dias > LIMITE_PARADO:
            parados.append({"caso": c, "categoria": est.categoria, "desde": est.momento,
                            "dias": dias, "aproximado": est.origem != "historico"})
    parados.sort(key=lambda p: -p["dias"])

    # ranking por servico
    por_servico: dict[str, dict] = defaultdict(lambda: {"novos": 0, "concedidos": 0, "indeferidos": 0})
    for c in novos:
        por_servico[c.servico]["novos"] += 1
    for c, ev in decisoes:
        por_servico[c.servico]["concedidos" if ev.categoria == "concedido" else "indeferidos"] += 1
    servicos = []
    for nome, v in por_servico.items():
        decididos = v["concedidos"] + v["indeferidos"]
        servicos.append({"servico": nome, **v, "decididos": decididos,
                         "taxa": (v["concedidos"] / decididos) if decididos else None})
    servicos.sort(key=lambda s: (-s["novos"], -s["decididos"], s["servico"]))

    conc = sum(1 for _, ev in decisoes if ev.categoria == "concedido")
    indef = len(decisoes) - conc
    return {
        "ref": ref,
        "novos": novos,
        "decisoes": decisoes,
        "decididos": len(decisoes),
        "concedidos": conc,
        "indeferidos": indef,
        "taxa_concessao": (conc / len(decisoes)) if decisoes else None,
        "decisoes_aproximadas": decisoes_aproximadas,
        "tempo_media": statistics.mean(tempos) if tempos else None,
        "tempo_mediana": statistics.median(tempos) if tempos else None,
        "tempo_n": len(tempos),
        "exigencias": episodios,
        "parados": parados,
        "parados_45": len(parados),
        "parados_90": sum(1 for p in parados if p["dias"] > LIMITE_PARADO_LONGO),
        "servicos": servicos,
        "ativos_no_ref": sum(1 for c in casos
                             if c.entrada_ref and c.entrada_ref <= ref.date()
                             and (_estado_em(c, ref) or Evento(ref, "", "")).categoria in ABERTAS),
        "total_base": len(casos),
        "novos_total": len(novos),
    }


def _data(d) -> str:
    return d.strftime("%d/%m/%Y") if d else ""


def _pct(x) -> str:
    return "-" if x is None else f"{x * 100:.1f}%"


def _dias(x) -> str:
    return "-" if x is None else f"{x:.1f} dias"


def _md_celula(s) -> str:
    return str(s).replace("|", "/").replace("\n", " ")


def _tabela(cabecalho: list[str], linhas: list[list]) -> list[str]:
    out = ["| " + " | ".join(cabecalho) + " |", "|" + "|".join(["---"] * len(cabecalho)) + "|"]
    for l in linhas:
        out.append("| " + " | ".join(_md_celula(x) for x in l) + " |")
    return out


def _linhas_csv(r: dict) -> list[dict]:
    linhas = []
    for c in r["novos"]:
        linhas.append({"secao": "novo", "protocolo": c.protocolo, "servico": c.servico,
                       "categoria": c.categoria_atual, "data_entrada": _data(c.entrada_ref),
                       "data_evento": "", "prazo": "", "situacao": "", "dias_sem_mudanca": "",
                       "observacao": "" if c.entrada else "entrada sem data_entrada (usou primeira leitura)"})
    for c, ev in r["decisoes"]:
        linhas.append({"secao": "decidido", "protocolo": c.protocolo, "servico": c.servico,
                       "categoria": ev.categoria, "data_entrada": _data(c.entrada_ref),
                       "data_evento": _data(ev.momento), "prazo": "", "situacao": "",
                       "dias_sem_mudanca": "",
                       "observacao": "data aproximada (ja decidido na primeira leitura)"
                       if ev.origem != "historico" else ""})
    for e in r["exigencias"]:
        c = e["caso"]
        linhas.append({"secao": "exigencia", "protocolo": c.protocolo, "servico": c.servico,
                       "categoria": "exigencia", "data_entrada": _data(c.entrada_ref),
                       "data_evento": _data(e["inicio"]), "prazo": _data(e["prazo"]),
                       "situacao": e["situacao"], "dias_sem_mudanca": "",
                       "observacao": ("prazo estimado" if e["origem_prazo"] == "estimado" else "")
                       + ("; data aproximada" if e["aproximado"] else "")})
    for p in r["parados"]:
        c = p["caso"]
        linhas.append({"secao": "parado", "protocolo": c.protocolo, "servico": c.servico,
                       "categoria": p["categoria"], "data_entrada": _data(c.entrada_ref),
                       "data_evento": _data(p["desde"]), "prazo": "", "situacao": "",
                       "dias_sem_mudanca": p["dias"],
                       "observacao": "sem historico: parado pode ser mais antigo"
                       if p["aproximado"] else ""})
    return linhas


def _markdown(titulo: str, ini: date, fim: date, r: dict, base_vazia: bool, gerado_em: datetime) -> str:
    L = [f"# {titulo}", "",
         f"Periodo: {_data(ini)} a {_data(fim)}  ",
         f"Posicao dos dados em: {_data(r['ref'])}  ",
         f"Gerado em: {gerado_em:%d/%m/%Y %H:%M}", ""]
    if base_vazia:
        L += ["**Banco local nao encontrado ou vazio.** O robo ainda nao rodou neste computador.", ""]
    exig = r["exigencias"]
    rec = len(exig)
    no_prazo = sum(1 for e in exig if e["situacao"] == "cumprida_no_prazo")
    fora = sum(1 for e in exig if e["situacao"] == "cumprida_fora_do_prazo")
    vencidas = sum(1 for e in exig if e["situacao"] == "vencida_em_aberto")
    abertas = sum(1 for e in exig if e["situacao"] == "em_aberto")

    L += ["## Resumo", ""]
    L += _tabela(["Indicador", "Valor"], [
        ["Requerimentos novos no periodo", len(r["novos"])],
        ["Decididos no periodo", r["decididos"]],
        ["  concedidos", r["concedidos"]],
        ["  indeferidos", r["indeferidos"]],
        ["Taxa de concessao", _pct(r["taxa_concessao"])],
        ["Tempo medio entrada -> decisao", _dias(r["tempo_media"])],
        ["Exigencias recebidas no periodo", rec],
        ["  cumpridas no prazo", no_prazo],
        ["  cumpridas fora do prazo", fora],
        ["  em aberto (prazo ainda corre)", abertas],
        ["  em aberto com prazo vencido", vencidas],
        [f"Parados ha mais de {LIMITE_PARADO} dias", r["parados_45"]],
        [f"Parados ha mais de {LIMITE_PARADO_LONGO} dias", r["parados_90"]],
        ["Requerimentos abertos na base (posicao atual)", r["ativos_no_ref"]],
    ]) + [""]

    L += ["## Decididos: concessao x indeferimento por servico", ""]
    com_decisao = [s for s in r["servicos"] if s["decididos"]]
    if com_decisao:
        L += _tabela(["Servico", "Concedidos", "Indeferidos", "Decididos", "Taxa de concessao"],
                     [[s["servico"], s["concedidos"], s["indeferidos"], s["decididos"], _pct(s["taxa"])]
                      for s in sorted(com_decisao, key=lambda s: (-s["decididos"], s["servico"]))])
    else:
        L.append("Nenhum requerimento decidido no periodo.")
    L.append("")

    L += ["## Tempo entre entrada e decisao", ""]
    L.append(f"- Base: {r['tempo_n']} decisoes com data exata (momento da mudanca no historico).")
    L.append(f"- Media: {_dias(r['tempo_media'])}. Mediana: {_dias(r['tempo_mediana'])}.")
    L.append(f"- Excluidas do calculo: {r['decisoes_aproximadas']} decisoes ja tomadas na primeira leitura "
             "(data aproximada).")
    L.append("- Entrada = data_entrada do GERID; sem ela, a primeira leitura do robo (tende a superestimar "
             "o tempo do lado de fora, nao o da decisao).")
    L.append("")

    L += ["## Exigencias", ""]
    if exig:
        L += _tabela(["Protocolo", "Servico", "Recebida", "Prazo", "Origem do prazo", "Situacao"],
                     [[e["caso"].protocolo, e["caso"].servico, _data(e["inicio"]), _data(e["prazo"]),
                       "tela" if e["origem_prazo"] == "tela" else "estimado", e["situacao"]]
                      for e in sorted(exig, key=lambda e: e["inicio"])])
    else:
        L.append("Nenhuma exigencia recebida no periodo.")
    L += ["", "Situacao 'cumprida' = saiu do status de exigencia (proxy; confirmar no GERID).", ""]

    L += [f"## Parados ha mais de {LIMITE_PARADO} dias sem mudanca", "",
          "Candidatos a analise de mandado de seguranca por demora. **Sugestao apenas**: conferir o prazo "
          "legal aplicavel e a situacao de cada processo antes de qualquer medida.", ""]
    if r["parados"]:
        L += _tabela(["Protocolo", "Servico", "Status", "Parado desde", "Dias", "Observacao"],
                     [[p["caso"].protocolo, p["caso"].servico, p["categoria"], _data(p["desde"]), p["dias"],
                       "sem historico: pode ser mais antigo" if p["aproximado"] else ""]
                      for p in r["parados"]])
    else:
        L.append("Nenhum requerimento aberto parado ha mais de 45 dias.")
    L.append("")

    L += ["## Ranking de servicos", ""]
    if r["servicos"]:
        L += _tabela(["#", "Servico", "Novos", "Decididos", "Taxa de concessao"],
                     [[i, s["servico"], s["novos"], s["decididos"], _pct(s["taxa"])]
                      for i, s in enumerate(r["servicos"][:15], 1)])
    else:
        L.append("Sem movimento de servicos no periodo.")
    L.append("")

    L += ["## Notas sobre a base", "",
          "- Fonte: banco local `.dados/gerid.db` (somente leitura). So ha historico desde a instalacao do robo.",
          "- Datas de decisao e exigencia = momento em que o robo viu a mudanca (pode ser ate 1 dia depois).",
          "- Este arquivo tem protocolos, mas nao tem CPF nem nome do requerente. Uso interno (saida/ e fora do git).",
          ""]
    return "\n".join(L)


def _gerar(ini: date, fim: date, titulo: str, nome_base: str, caminho_db, pasta_saida,
           agora: datetime | None) -> dict:
    casos = _carregar(caminho_db, config.carregar_telas())
    gerado = agora or datetime.now()
    r = _analisar(casos, ini, fim, agora)
    pasta = Path(pasta_saida) if pasta_saida else config.PASTA_SAIDA
    pasta.mkdir(parents=True, exist_ok=True)
    md_path = pasta / f"{nome_base}.md"
    csv_path = pasta / f"{nome_base}.csv"
    md_path.write_text(_markdown(titulo, ini, fim, r, base_vazia=not casos, gerado_em=gerado),
                       encoding="utf-8")
    with csv_path.open("w", encoding="utf-8-sig", newline="") as fh:
        w = csv.DictWriter(fh, fieldnames=CAMPOS_CSV, delimiter=";")
        w.writeheader()
        w.writerows(_linhas_csv(r))
    resumo = {k: v for k, v in r.items() if k not in ("novos", "decisoes", "exigencias", "parados", "ref")}
    return {"md": md_path, "csv": csv_path, "resumo": resumo}


def gerar_mes(ano: int, mes: int, caminho_db=None, pasta_saida=None, agora: datetime | None = None) -> dict:
    """Relatorio do mes civil. Devolve {'md': Path, 'csv': Path, 'resumo': dict}."""
    ini = date(ano, mes, 1)
    fim = (date(ano + (mes == 12), mes % 12 + 1, 1) - timedelta(days=1))
    titulo = f"Relatorio gerencial - {MESES[mes - 1].capitalize()}/{ano}"
    return _gerar(ini, fim, titulo, f"relatorio_{ano:04d}-{mes:02d}", caminho_db, pasta_saida, agora)


def gerar_semana(fim: date | None = None, caminho_db=None, pasta_saida=None,
                 agora: datetime | None = None) -> dict:
    """Relatorio dos 7 dias terminando em `fim` (default: hoje)."""
    fim = fim or (agora.date() if agora else date.today())
    ini = fim - timedelta(days=6)
    titulo = f"Relatorio semanal - {_data(ini)} a {_data(fim)}"
    return _gerar(ini, fim, titulo, f"relatorio_semana_{fim:%Y-%m-%d}", caminho_db, pasta_saida, agora)


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(prog="python -m gerid.relatorio",
                                description="Relatorio gerencial do GERID (somente leitura do banco local).")
    g = p.add_mutually_exclusive_group(required=True)
    g.add_argument("--mes", metavar="AAAA-MM", help="ex.: 2026-12")
    g.add_argument("--semana", action="store_true", help="7 dias terminando em --fim (default: hoje)")
    p.add_argument("--fim", metavar="AAAA-MM-DD", help="ultimo dia da semana")
    args = p.parse_args(argv)

    if args.mes:
        try:
            ano, mes = (int(x) for x in args.mes.split("-"))
            if not 1 <= mes <= 12:
                raise ValueError
        except ValueError:
            p.error("--mes deve ser AAAA-MM, ex.: 2026-12")
        r = gerar_mes(ano, mes)
    else:
        fim = None
        if args.fim:
            try:
                fim = date.fromisoformat(args.fim)
            except ValueError:
                p.error("--fim deve ser AAAA-MM-DD")
        r = gerar_semana(fim)

    res = r["resumo"]
    print(f"Relatorio gravado: {r['md']}")
    print(f"Planilha: {r['csv']}")
    print(f"Novos: {res['novos_total']} | decididos: {res['decididos']}"
          f" (concedidos {res['concedidos']}, indeferidos {res['indeferidos']})")
    print(f"Parados >{LIMITE_PARADO} dias: {res['parados_45']} | >{LIMITE_PARADO_LONGO} dias: {res['parados_90']}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
