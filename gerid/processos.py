"""Processos JUDICIAIS: le a lista de processos e consulta a API publica DataJud (CNJ).

Fontes da lista (somadas, sem repetir):
  - arquivo processos.txt na raiz do projeto (fora do git) ou PROCESSOS_ARQUIVO no .env.
    Um numero CNJ por linha; '#' comenta; aceita com ou sem pontuacao.
  - SISTEMA_PROCESSOS_URL (GET, Bearer SISTEMA_TOKEN) retornando [{"numero": "..."}].

Consulta: POST https://api-publica.datajud.cnj.jus.br/api_publica_<alias>/_search
  Header: Authorization: APIKey <DATAJUD_KEY>
  Chave publica: wiki do DataJud, https://datajud-wiki.cnj.jus.br (secao "API Publica").
  A chave e publica, mas fica no .env para nao ficar no codigo.

Uso no lote diario:
  dados = processos.atualizar()
  lote["processos"] = dados["processos"]
  lote["novidades_processos"] = dados["novidades"]

Cache de leituras: .dados/processos.json (movimentos ja vistos por numero). Na primeira
leitura de um processo, a rotina so grava a linha de base e NAO marca movimentos como novos.
Se a consulta falhar, o cache daquele processo nao muda, e a novidade aparece no dia seguinte.
"""
from __future__ import annotations

import json
import logging
import os
import re
import time
import urllib.request
from datetime import datetime
from pathlib import Path

from . import config

log = logging.getLogger("gerid")

URL_DATAJUD = "https://api-publica.datajud.cnj.jus.br/api_publica_{alias}/_search"
ARQ_CACHE = config.PASTA_DADOS / "processos.json"
ARQ_LISTA_PADRAO = config.RAIZ / "processos.txt"
PAUSA_PADRAO = float(os.getenv("PROCESSOS_PAUSA_SEG", "1.0"))  # pausa entre consultas
MAX_CHAVES_CACHE = 500  # movimentos guardados por processo (os mais recentes)

CNJ_RE = re.compile(r"\d{7}-?\d{2}\.?\d{4}\.?\d\.?\d{2}\.?\d{4}")

# Codigo TR do segmento estadual (J=8) -> sigla da UF (ordem da tabela CNJ)
UF_POR_TR = {
    "01": "ac", "02": "al", "03": "ap", "04": "am", "05": "ba", "06": "ce", "07": "df",
    "08": "es", "09": "go", "10": "ma", "11": "mt", "12": "ms", "13": "mg", "14": "pa",
    "15": "pb", "16": "pr", "17": "pe", "18": "pi", "19": "rj", "20": "rn", "21": "rs",
    "22": "ro", "23": "rr", "24": "sc", "25": "se", "26": "sp", "27": "to",
}


def so_digitos(texto: str) -> str:
    return re.sub(r"\D", "", texto or "")


def montar_cnj(seq: str, ano: str, j: str, tr: str, orgao: str) -> str:
    """Monta os 20 digitos do CNJ calculando o digito verificador (Res. CNJ 65/2008)."""
    base = f"{seq}{ano}{j}{tr}{orgao}00"
    dv = 98 - int(base) % 97
    return f"{seq}{dv:02d}{ano}{j}{tr}{orgao}"


def validar_cnj(numero: str) -> str:
    """Devolve os 20 digitos do numero CNJ. Levanta ValueError se for invalido."""
    d = so_digitos(numero)
    if len(d) != 20:
        raise ValueError(f"numero CNJ deve ter 20 digitos: {numero!r}")
    if montar_cnj(d[:7], d[9:13], d[13], d[14:16], d[16:]) != d:
        raise ValueError(f"digito verificador invalido: {numero!r}")
    return d


def formatar_cnj(numero: str) -> str:
    d = validar_cnj(numero)
    return f"{d[:7]}-{d[7:9]}.{d[9:13]}.{d[13]}.{d[14:16]}.{d[16:]}"


def alias_datajud(numero: str) -> tuple[str, str]:
    """(sigla do tribunal, alias da API DataJud). Ex.: TJSP / tjsp.

    Segmento J (digito 14): 3 STJ, 4 Justica Federal (TRF), 5 Trabalho (TRT/TST),
    6 Eleitoral (TSE/TRE), 7 Militar da Uniao (STM), 8 Estadual (TJ).
    """
    d = validar_cnj(numero)
    j, tr = d[13], d[14:16]
    if j == "3" and tr == "00":
        return "STJ", "stj"
    if j == "4" and tr in {f"{n:02d}" for n in range(1, 7)}:
        return f"TRF{int(tr)}", f"trf{int(tr)}"
    if j == "5" and tr == "00":
        return "TST", "tst"
    if j == "5" and tr != "00":
        return f"TRT{int(tr)}", f"trt{int(tr)}"
    if j == "6" and tr == "00":
        return "TSE", "tse"
    if j == "6" and tr in UF_POR_TR:
        return f"TRE-{UF_POR_TR[tr].upper()}", f"tre-{UF_POR_TR[tr]}"
    if j == "7" and tr == "00":
        return "STM", "stm"
    if j == "8" and tr in UF_POR_TR:
        return f"TJ{UF_POR_TR[tr].upper()}", f"tj{UF_POR_TR[tr]}"
    raise ValueError(f"tribunal sem alias DataJud (J={j}, TR={tr}): {numero!r}")


# ---------- datas ----------

def _ordem(raw: str) -> str:
    """Chave de ordenacao: AAAAMMDDHHMMSS (aceita '20261210142300' ou '2026-12-10T14:23:00Z')."""
    return so_digitos(raw)[:14].ljust(14, "0")


def _data_br(raw: str) -> str:
    d = so_digitos(raw)
    if len(d) < 8:
        return ""
    return f"{d[6:8]}/{d[4:6]}/{d[0:4]}"


# ---------- normalizacao ----------

def normalizar(numero: str, fonte: dict, sigla: str, movimentos: list[dict]) -> dict:
    """Transforma o _source do DataJud no formato do lote."""
    assuntos = [a.get("nome") for a in fonte.get("assuntos") or [] if a.get("nome")]
    ultima = movimentos[-1] if movimentos else None
    return {
        "numero": formatar_cnj(numero),
        "tribunal": sigla,
        "classe": (fonte.get("classe") or {}).get("nome"),
        "assuntos": assuntos,
        "orgao_julgador": (fonte.get("orgaoJulgador") or {}).get("nome"),
        "ultima_movimentacao": (
            {"data": ultima["data"], "nome": ultima["nome"]} if ultima else None
        ),
        "lido_em": datetime.now().isoformat(timespec="seconds"),
    }


def extrair_movimentos(fonte: dict) -> list[dict]:
    """Movimentos ordenados do mais antigo para o mais recente, com chave estavel."""
    movs = []
    for m in fonte.get("movimentos") or []:
        raw = str(m.get("dataHora") or "")
        nome = m.get("nome") or ""
        movs.append({
            "chave": f"{_ordem(raw)}|{m.get('codigo')}|{nome}",
            "data": _data_br(raw),
            "nome": nome,
            "_ordem": _ordem(raw),
        })
    movs.sort(key=lambda m: m["_ordem"])
    return movs


def detectar_novos(digitos: str, movimentos: list[dict], cache: dict) -> list[dict]:
    """Movimentos que nao estavam no cache. Atualiza o cache em memoria.

    Primeira leitura do processo: grava a linha de base e devolve [].
    """
    chaves_atuais = [m["chave"] for m in movimentos]
    anterior = cache.get(digitos)
    if anterior is None:
        novos = []
    else:
        vistas = set(anterior.get("chaves", []))
        novos = [m for m in movimentos if m["chave"] not in vistas]
    cache[digitos] = {"chaves": chaves_atuais[-MAX_CHAVES_CACHE:],
                      "lido_em": datetime.now().isoformat(timespec="seconds")}
    return [{"data": m["data"], "nome": m["nome"]} for m in novos]


# ---------- cache ----------

def _ler_cache() -> dict:
    try:
        dados = json.loads(Path(ARQ_CACHE).read_text(encoding="utf-8"))
        return dados.get("processos", {})
    except (OSError, ValueError):
        return {}


def _gravar_cache(processos: dict) -> None:
    arq = Path(ARQ_CACHE)
    arq.parent.mkdir(parents=True, exist_ok=True)
    tmp = arq.with_suffix(".tmp")
    tmp.write_text(json.dumps({"processos": processos}, ensure_ascii=False, indent=2), encoding="utf-8")
    os.replace(tmp, arq)


# ---------- lista de processos ----------

def ler_arquivo_lista(caminho) -> list[str]:
    numeros = []
    for linha in Path(caminho).read_text(encoding="utf-8").splitlines():
        linha = linha.split("#", 1)[0].strip()
        if not linha:
            continue
        m = CNJ_RE.search(linha)
        numeros.append(m.group(0) if m else linha)  # sem padrao: a validacao acusa o erro
    return numeros


def _get_json(url: str, cab: dict):
    req = urllib.request.Request(url, headers=cab, method="GET")
    with urllib.request.urlopen(req, timeout=60) as resp:
        return json.loads(resp.read().decode("utf-8"))


def ler_sistema() -> list[str]:
    url = os.getenv("SISTEMA_PROCESSOS_URL", "").strip()
    if not url:
        return []
    cab = {"Accept": "application/json", "User-Agent": "gerid-processos/1.0"}
    if os.getenv("SISTEMA_TOKEN"):
        cab["Authorization"] = f"Bearer {os.getenv('SISTEMA_TOKEN')}"
    dados = _get_json(url, cab)
    return [str(i["numero"]) for i in dados if isinstance(i, dict) and i.get("numero")]


def lista_processos() -> tuple[list[str], list[str]]:
    """(numeros sem repetir, avisos). Falha do sistema vira aviso, nao derruba a rotina."""
    numeros: list[str] = []
    avisos: list[str] = []
    arq_env = os.getenv("PROCESSOS_ARQUIVO", "").strip()
    arq = Path(arq_env) if arq_env else ARQ_LISTA_PADRAO
    if arq.exists():
        numeros += ler_arquivo_lista(arq)
    elif arq_env:
        avisos.append(f"arquivo de processos nao encontrado: {arq}")
    try:
        numeros += ler_sistema()
    except Exception as e:
        avisos.append(f"lista do sistema indisponivel: {e}")
    vistos, unicos = set(), []
    for n in numeros:
        chave = so_digitos(n) or n
        if chave not in vistos:
            vistos.add(chave)
            unicos.append(n)
    return unicos, avisos


# ---------- consulta DataJud ----------

def _post_json(url: str, corpo: dict, cab: dict) -> dict:
    req = urllib.request.Request(url, data=json.dumps(corpo).encode("utf-8"), headers=cab, method="POST")
    with urllib.request.urlopen(req, timeout=60) as resp:
        return json.loads(resp.read().decode("utf-8"))


def consultar_numero(numero: str, chave: str) -> dict | None:
    """_source do DataJud para o numero, ou None se nao existir."""
    _, alias = alias_datajud(numero)
    corpo = {"query": {"match": {"numeroProcesso": validar_cnj(numero)}}}
    cab = {
        "Authorization": f"APIKey {chave}",
        "Content-Type": "application/json",
        "User-Agent": "gerid-processos/1.0",
    }
    resp = _post_json(URL_DATAJUD.format(alias=alias), corpo, cab)
    hits = (resp.get("hits") or {}).get("hits") or []
    return hits[0].get("_source") if hits else None


def atualizar(numeros: list[str] | None = None, pausa: float | None = None) -> dict:
    """Consulta os processos e devolve {"processos", "novidades", "avisos", "erro"}.

    processos: um item por numero (com "erro" quando a consulta falhou).
    novidades: [{"numero", "tribunal", "movimentos": [{"data", "nome"}]}] so com movimentos novos.
    """
    avisos: list[str] = []
    if numeros is None:
        numeros, avisos = lista_processos()
    resultado = {"processos": [], "novidades": [], "avisos": avisos, "erro": None}
    if not numeros:
        resultado["erro"] = "nenhum processo na lista"
        return resultado
    chave = os.getenv("DATAJUD_KEY", "").strip()
    if not chave:
        resultado["erro"] = "DATAJUD_KEY nao configurada no .env (chave publica do DataJud)"
        return resultado

    pausa = PAUSA_PADRAO if pausa is None else pausa
    cache = _ler_cache()
    for i, numero in enumerate(numeros):
        if i and pausa:
            time.sleep(pausa)
        try:
            sigla, _ = alias_datajud(numero)
            fonte = consultar_numero(numero, chave)
        except Exception as e:  # rede, HTTP, numero invalido, tribunal sem alias
            log.warning("DataJud: %s falhou: %s", numero, e)
            resultado["processos"].append({"numero": str(numero), "erro": str(e)})
            continue
        if fonte is None:
            resultado["processos"].append({
                "numero": formatar_cnj(numero), "tribunal": sigla,
                "erro": "nao encontrado no DataJud",
            })
            continue
        digitos = validar_cnj(numero)
        movs = extrair_movimentos(fonte)
        novos = detectar_novos(digitos, movs, cache)
        resultado["processos"].append(normalizar(numero, fonte, sigla, movs))
        if novos:
            resultado["novidades"].append({
                "numero": formatar_cnj(numero), "tribunal": sigla, "movimentos": novos,
            })
    _gravar_cache(cache)
    return resultado
