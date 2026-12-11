"""Guarda a ultima leitura (SQLite local, fora do git) para saber o que MUDOU desde a anterior."""
from __future__ import annotations

import json
import sqlite3
from dataclasses import fields
from datetime import datetime
from pathlib import Path

from . import config
from .modelos import Requerimento

TIMEOUT_LOCK_S = 30  # se outra execucao segura o banco, espera; nao corrompe


def _conectar(caminho=None) -> sqlite3.Connection:
    caminho = Path(caminho or config.ARQ_BANCO)
    caminho.parent.mkdir(parents=True, exist_ok=True)
    # isolation_level=None: transacao controlada por nos (BEGIN IMMEDIATE), evita leitura/escrita fora de ordem
    con = sqlite3.connect(caminho, timeout=TIMEOUT_LOCK_S, isolation_level=None)
    con.execute("""CREATE TABLE IF NOT EXISTS requerimentos (
        protocolo TEXT PRIMARY KEY, dados TEXT, categoria TEXT, status TEXT,
        visto_primeiro TEXT, visto_ultimo TEXT)""")
    con.execute("""CREATE TABLE IF NOT EXISTS historico (
        quando TEXT, protocolo TEXT, de TEXT, para TEXT)""")
    colunas = {linha[1] for linha in con.execute("PRAGMA table_info(requerimentos)")}
    if "sumiu_em" not in colunas:  # migracao: bancos criados antes desta coluna
        con.execute("ALTER TABLE requerimentos ADD COLUMN sumiu_em TEXT")
    return con


def _aplicar(con: sqlite3.Connection, reqs: list[Requerimento], agora: str) -> dict:
    antigos = {p: s for p, s in con.execute("SELECT protocolo, status FROM requerimentos")}
    sumidos_antes = {p for (p,) in con.execute("SELECT protocolo FROM requerimentos WHERE sumiu_em IS NOT NULL")}
    primeira_vez = not antigos
    atuais = {r.protocolo for r in reqs}
    # Leitura vazia com banco preenchido: quase sempre falha de leitura, nao "todos concluidos".
    # Nao grava nada e nao marca tudo como sumido.
    if not atuais and antigos:
        return {"novos": [], "mudaram": [], "sumiram": [], "primeira_vez": False, "leitura_vazia": True}
    novos, mudaram, tratados = [], [], set()
    for r in reqs:
        if r.protocolo in tratados:
            continue  # mesmo protocolo duas vezes na leitura: vale a primeira
        tratados.add(r.protocolo)
        dados = json.dumps(r.to_dict(), ensure_ascii=False)
        if r.protocolo not in antigos:
            novos.append(r)
            con.execute("INSERT INTO requerimentos (protocolo, dados, categoria, status, visto_primeiro, visto_ultimo) "
                        "VALUES (?,?,?,?,?,?)", (r.protocolo, dados, r.categoria, r.status, agora, agora))
        else:
            if antigos[r.protocolo] != r.status:
                mudaram.append((r, antigos[r.protocolo]))
                con.execute("INSERT INTO historico VALUES (?,?,?,?)", (agora, r.protocolo, antigos[r.protocolo], r.status))
            # voltou depois de sumir: limpa a marca para que um novo sumico seja reportado de novo
            con.execute("UPDATE requerimentos SET dados=?, categoria=?, status=?, visto_ultimo=?, sumiu_em=NULL "
                        "WHERE protocolo=?", (dados, r.categoria, r.status, agora, r.protocolo))
    # so reporta o PRIMEIRO sumico; nas leituras seguintes o protocolo ja esta marcado e fica quieto
    sumiram = [p for p in antigos if p not in atuais and p not in sumidos_antes]
    for p in sumiram:
        con.execute("UPDATE requerimentos SET sumiu_em=? WHERE protocolo=?", (agora, p))
    return {"novos": [] if primeira_vez else novos, "mudaram": mudaram, "sumiram": sumiram,
            "primeira_vez": primeira_vez, "leitura_vazia": False}


def comparar_e_salvar(reqs: list[Requerimento], caminho=None) -> dict:
    """Devolve {'novos': [...], 'mudaram': [(req, status_antigo)], 'sumiram': [protocolos],
    'primeira_vez': bool, 'leitura_vazia': bool}."""
    agora = datetime.now().isoformat(timespec="seconds")
    con = _conectar(caminho)
    try:
        con.execute("BEGIN IMMEDIATE")  # trava o banco: leitura e escrita da mesma rodada sao atomicas
        try:
            resultado = _aplicar(con, reqs, agora)
            con.execute("COMMIT")
        except BaseException:
            con.execute("ROLLBACK")
            raise
        return resultado
    finally:
        con.close()  # sempre fecha: conexao aberta segurava o arquivo travado


def carregar(caminho=None) -> list[Requerimento]:
    campos = {f.name for f in fields(Requerimento)}
    con = _conectar(caminho)
    try:
        linhas = con.execute("SELECT dados FROM requerimentos").fetchall()
    finally:
        con.close()
    # ignora chaves de versoes antigas/novas do modelo em vez de quebrar a leitura
    return [Requerimento(**{k: v for k, v in json.loads(d).items() if k in campos}) for (d,) in linhas]
