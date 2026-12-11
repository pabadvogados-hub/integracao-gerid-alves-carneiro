"""Guarda a ultima leitura (SQLite local, fora do git) para saber o que MUDOU desde a anterior."""
from __future__ import annotations

import json
import sqlite3
from datetime import datetime

from . import config
from .modelos import Requerimento


def _conectar(caminho=None) -> sqlite3.Connection:
    caminho = caminho or config.ARQ_BANCO
    caminho.parent.mkdir(exist_ok=True)
    con = sqlite3.connect(caminho)
    con.execute("""CREATE TABLE IF NOT EXISTS requerimentos (
        protocolo TEXT PRIMARY KEY, dados TEXT, categoria TEXT, status TEXT,
        visto_primeiro TEXT, visto_ultimo TEXT)""")
    con.execute("""CREATE TABLE IF NOT EXISTS historico (
        quando TEXT, protocolo TEXT, de TEXT, para TEXT)""")
    return con


def comparar_e_salvar(reqs: list[Requerimento], caminho=None) -> dict:
    """Devolve {'novos': [...], 'mudaram': [(req, status_antigo)], 'sumiram': [protocolos]}."""
    agora = datetime.now().isoformat(timespec="seconds")
    con = _conectar(caminho)
    antigos = {p: s for p, s in con.execute("SELECT protocolo, status FROM requerimentos")}
    primeira_vez = not antigos
    novos, mudaram = [], []
    for r in reqs:
        if r.protocolo not in antigos:
            novos.append(r)
            con.execute("INSERT INTO requerimentos VALUES (?,?,?,?,?,?)",
                        (r.protocolo, json.dumps(r.to_dict(), ensure_ascii=False), r.categoria, r.status, agora, agora))
        else:
            if antigos[r.protocolo] != r.status:
                mudaram.append((r, antigos[r.protocolo]))
                con.execute("INSERT INTO historico VALUES (?,?,?,?)", (agora, r.protocolo, antigos[r.protocolo], r.status))
            con.execute("UPDATE requerimentos SET dados=?, categoria=?, status=?, visto_ultimo=? WHERE protocolo=?",
                        (json.dumps(r.to_dict(), ensure_ascii=False), r.categoria, r.status, agora, r.protocolo))
    atuais = {r.protocolo for r in reqs}
    sumiram = [p for p in antigos if p not in atuais]
    con.commit()
    con.close()
    return {"novos": [] if primeira_vez else novos, "mudaram": mudaram, "sumiram": sumiram,
            "primeira_vez": primeira_vez}


def carregar(caminho=None) -> list[Requerimento]:
    con = _conectar(caminho)
    linhas = con.execute("SELECT dados FROM requerimentos").fetchall()
    con.close()
    return [Requerimento(**json.loads(d)) for (d,) in linhas]
