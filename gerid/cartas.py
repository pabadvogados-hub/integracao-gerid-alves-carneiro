"""Le as cartas do INSS (PDFs baixados por documentos.py) e extrai os dados em campos.

Tipos: concessao, indeferimento, exigencia, decisao, pericia.
Leitor de PDF: pypdf (preferido) ou pdfminer.six. Sem nenhum dos dois, avisa e nao le.
Cache por hash do arquivo em .dados/cartas.json (so guarda leituras bem-sucedidas).

Uso:
    from gerid.cartas import ler_pasta, ler_requerimento
    cartas = ler_pasta(pasta)            # list[dict], um por PDF
    consolidado = ler_requerimento(r)    # dict com o resumo do requerimento
"""
from __future__ import annotations

import hashlib
import io
import json
import logging
import os
import re
from datetime import date
from pathlib import Path

from . import config
from .modelos import ler_data, sem_acento

log = logging.getLogger("gerid")

VERSAO_PARSER = 1
ARQ_CACHE = config.PASTA_DADOS / "cartas.json"

# Tabela parcial de especies (codigo -> nome). Se a carta trouxer o nome, o nome da carta prevalece.
ESPECIES = {
    "21": "Pensão por morte previdenciária",
    "25": "Auxílio-reclusão",
    "31": "Auxílio por incapacidade temporária",
    "32": "Aposentadoria por invalidez",
    "41": "Aposentadoria por idade",
    "42": "Aposentadoria por tempo de contribuição",
    "80": "Salário-maternidade",
    "87": "Amparo social à pessoa com deficiência (BPC/LOAS)",
    "88": "Amparo social ao idoso (BPC/LOAS)",
}

# Ordem importa. Primeiro tenta o cabecalho (primeiras linhas), depois o texto inteiro.
# "indeferido" (adjetivo) fica por ultimo: cartas de exigencia costumam dizer "sera indeferido".
_REGRAS_TIPO = (
    ("concessao", r"concessao de beneficio|carta de concessao|ato de concessao|beneficio concedido"),
    ("pericia", r"(pericia|avaliacao social)[^\n]*exigencia|exigencia[^\n]*(pericia|avaliacao social)|agendamento"),
    ("indeferimento", r"indeferimento"),
    ("exigencia", r"exigencia"),
    ("decisao", r"decisao"),
    ("indeferimento", r"indeferid"),
)

_DATA = r"(\d{2}/\d{2}/\d{4})"
_NB = re.compile(r"\bNB\b\.?\s*[:\-]?\s*(\d{3}\.?\d{3}\.?\d{3}[-.]?\d|\d{10})", re.I)
_ESPECIE = re.compile(r"esp[eé]cie[^\n:]{0,25}:?\s*(\d{2})\b\s*[-–:]?\s*([^\n]{0,80})", re.I)
_PERICIA = re.compile(r"per[ií]cia|avalia[cç][aã]o\s+social", re.I)
_LABEL_LINHA = re.compile(r"^\s*[A-Za-zÀ-ÿ()\- ]{2,50}:\s")
_MOTIVO = re.compile(r"motivo(?:\s+do\s+indeferimento|\s+da\s+decis[aã]o)?\s*[:\-]\s*(.*)", re.I)


class SemLeitorPDF(RuntimeError):
    pass


# ---------- leitura do PDF ----------

def motor_pdf() -> str | None:
    """'pypdf', 'pdfminer' ou None (nenhum instalado)."""
    try:
        import pypdf  # noqa: F401
        return "pypdf"
    except ImportError:
        pass
    try:
        import pdfminer.high_level  # noqa: F401
        return "pdfminer"
    except ImportError:
        return None


def extrair_texto(dados: bytes) -> str:
    """Texto de um PDF (bytes). Levanta SemLeitorPDF se nao houver pypdf nem pdfminer."""
    motor = motor_pdf()
    if motor == "pypdf":
        from pypdf import PdfReader
        leitor = PdfReader(io.BytesIO(dados))
        return "\n".join((p.extract_text() or "") for p in leitor.pages)
    if motor == "pdfminer":
        from pdfminer.high_level import extract_text
        return extract_text(io.BytesIO(dados)) or ""
    raise SemLeitorPDF("nenhum leitor de PDF instalado (pip install pypdf)")


# ---------- parse do texto ----------

def _nb(texto: str) -> str | None:
    m = _NB.search(texto)
    if not m:
        return None
    d = re.sub(r"\D", "", m.group(1))
    return f"{d[:3]}.{d[3:6]}.{d[6:9]}-{d[9:]}" if len(d) == 10 else None


def _especie(texto: str) -> tuple[str | None, str | None]:
    m = _ESPECIE.search(texto)
    if not m:
        return None, None
    codigo = m.group(1)
    nome = re.split(r"\s{2,}|\s*\b(?:data|nb|der|dib|dip)\b", m.group(2), flags=re.I)[0].strip(" .-–")
    return codigo, (nome or ESPECIES.get(codigo))


def _rotulo(rotulos: str, texto: str) -> str | None:
    m = re.search(rf"(?:{rotulos})[^\n\d]{{0,40}}{_DATA}", texto, re.I)
    return m.group(1) if m else None


def _prazo(texto: str) -> str | None:
    # "Prazo para cumprimento: 30 dias (ate 20/12/2026)": pode haver numeros antes da data
    m = re.search(r"prazo[^\n]{0,80}?" + _DATA, texto, re.I)
    return m.group(1) if m else None


def _dinheiro(s: str) -> float:
    return round(float(s.replace(".", "").replace(",", ".")), 2)


def _valor(rotulo_regex: str, texto: str) -> float | None:
    m = re.search(rotulo_regex, texto, re.I)
    return _dinheiro(m.group(1)) if m else None


def _motivo(texto: str) -> str | None:
    linhas = texto.splitlines()
    for i, linha in enumerate(linhas):
        m = _MOTIVO.search(linha)
        if not m:
            continue
        partes = [m.group(1).strip()]
        for prox in linhas[i + 1:]:
            if not prox.strip() or _LABEL_LINHA.match(prox):
                break
            partes.append(prox.strip())
        txt = re.sub(r"\s+", " ", " ".join(p for p in partes if p)).strip()
        return txt[:600] or None
    return None


def _pericia(texto: str) -> dict | None:
    m = _PERICIA.search(texto)
    if not m:
        return None
    janela = texto[m.start(): m.start() + 500]
    md = (re.search(r"(?:agendad[ao]|data\s+da\s+per[ií]cia|data)[^\n\d]{0,30}" + _DATA, janela, re.I)
          or re.search(_DATA, janela))
    mh = re.search(r"(\d{1,2})\s*(?:h|:)\s*(\d{2})", janela, re.I)
    ml = re.search(r"local[^\n:]{0,30}:\s*([^\n]{3,200})", janela, re.I)
    if not (md or ml):
        return None
    tipo = "avaliacao_social" if re.search(r"avalia[cç][aã]o\s+social", janela, re.I) else "pericia_medica"
    return {
        "tipo": tipo,
        "data": md.group(1) if md else None,
        "hora": f"{int(mh.group(1)):02d}:{mh.group(2)}" if mh else None,
        "local": ml.group(1).strip() if ml else None,
    }


def identificar_tipo(texto: str) -> str:
    linhas = [ln for ln in (texto or "").splitlines() if ln.strip()]
    cabecalho = sem_acento("\n".join(linhas[:4]))
    for alvo in (cabecalho, sem_acento(texto or "")):
        for tipo, padrao in _REGRAS_TIPO:
            if re.search(padrao, alvo):
                return tipo
    return "desconhecido"


def analisar_texto(texto: str) -> dict:
    """Campos de uma carta a partir do texto. Campo ausente vem None."""
    texto = texto or ""
    tipo = identificar_tipo(texto)
    codigo, nome = _especie(texto)
    return {
        "tipo": tipo,
        "nb": _nb(texto),
        "especie_codigo": codigo,
        "especie_nome": nome,
        "der": _rotulo(r"\bDER\b|data\s+de\s+entrada(?:\s+do\s+requerimento)?", texto),
        "dib": _rotulo(r"\bDIB\b|data\s+de\s+in[ií]cio\s+do\s+benef[ií]cio", texto),
        "dip": _rotulo(r"\bDIP\b|data\s+de\s+in[ií]cio\s+do\s+pagamento", texto),
        "rmi": _valor(r"(?:\bRMI\b|renda\s+mensal\s+inicial)[^\n]{0,60}?R\$\s*([\d.]+,\d{2})", texto),
        "valor": _valor(r"valor\s+(?:mensal\s+)?(?:do\s+benef[ií]cio|da\s+renda\s+mensal|a\s+pagar)"
                        r"[^\n]{0,30}?R\$\s*([\d.]+,\d{2})", texto),
        "motivo": _motivo(texto),
        "ciencia": (_rotulo(r"data\s+(?:da\s+)?ci[eê]ncia", texto)
                    or _rotulo(r"ci[eê]ncia", texto)),
        "emissao": _rotulo(r"(?:data\s+de\s+)?emiss[aã]o", texto),
        "prazo": (_prazo(texto) if tipo in ("exigencia", "pericia") else None),
        "pericia": _pericia(texto),
        "chars": len(texto.strip()),
    }


# ---------- cache ----------

def _ler_cache() -> dict:
    vazio = {"versao": VERSAO_PARSER, "itens": {}}
    try:
        dados = json.loads(ARQ_CACHE.read_text(encoding="utf-8"))
        if dados.get("versao") == VERSAO_PARSER and isinstance(dados.get("itens"), dict):
            return dados
    except (OSError, ValueError):
        pass
    return vazio


def _gravar_cache(cache: dict) -> None:
    ARQ_CACHE.parent.mkdir(parents=True, exist_ok=True)
    tmp = ARQ_CACHE.with_suffix(".tmp")
    tmp.write_text(json.dumps(cache, ensure_ascii=False, indent=1), encoding="utf-8")
    os.replace(tmp, ARQ_CACHE)


# ---------- API publica ----------

def _erro(arq: Path, h: str | None, msg: str) -> dict:
    return {"arquivo": arq.name, "caminho": str(arq), "sha256": h, "tipo": "desconhecido",
            "erro": msg}


def ler_pasta(pasta) -> list[dict]:
    """Le todos os PDFs da pasta (recursivo). Um dict por PDF; PDF com problema vem com 'erro'."""
    pasta = Path(pasta)
    if not pasta.is_dir():
        return []
    pdfs = sorted(p for p in pasta.rglob("*") if p.is_file() and p.suffix.lower() == ".pdf")
    if not pdfs:
        return []
    sem_motor = motor_pdf() is None
    if sem_motor:
        log.warning("cartas: nenhum leitor de PDF instalado (pip install pypdf). %d PDF(s) nao lidos", len(pdfs))

    cache = _ler_cache()
    mudou = False
    resultados = []
    for arq in pdfs:
        try:
            dados = arq.read_bytes()
        except OSError as e:
            resultados.append(_erro(arq, None, f"nao foi possivel ler o arquivo ({e})"))
            continue
        h = hashlib.sha256(dados).hexdigest()
        if h in cache["itens"]:
            resultados.append({**cache["itens"][h], "arquivo": arq.name, "caminho": str(arq)})
            continue
        if sem_motor:
            resultados.append(_erro(arq, h, "sem leitor de PDF instalado (pip install pypdf)"))
            continue
        try:
            texto = extrair_texto(dados)
        except Exception as e:  # PDF corrompido, protegido por senha etc.
            resultados.append(_erro(arq, h, f"falha ao abrir o PDF ({e})"))
            continue
        info = analisar_texto(texto)
        if not texto.strip():
            info["erro"] = "sem texto extraido (PDF escaneado? precisa de OCR)"
            resultados.append({**info, "arquivo": arq.name, "caminho": str(arq), "sha256": h})
            continue
        info.update(arquivo=arq.name, caminho=str(arq), sha256=h, erro=None)
        resultados.append(info)
        cache["itens"][h] = {k: v for k, v in info.items() if k not in ("arquivo", "caminho")}
        mudou = True

    if mudou:
        _gravar_cache(cache)
    return resultados


def _campo(r, nome: str):
    if isinstance(r, dict):
        return r.get(nome)
    return getattr(r, nome, None)


def _pasta_do_requerimento(r) -> Path | None:
    if isinstance(r, dict):
        return Path(r["pasta"]) if r.get("pasta") else None
    try:
        from .documentos import pasta_do_cliente  # importa playwright; pode nao estar instalado
    except ImportError:
        return None
    try:
        return pasta_do_cliente(r)
    except Exception:
        return None


def _chave_data(carta: dict) -> date:
    return ler_data(carta.get("emissao") or carta.get("ciencia")) or date.min


def ler_requerimento(r, pasta=None) -> dict:
    """Resumo consolidado das cartas de um requerimento.

    r: objeto com .protocolo/.requerente (Requerimento) ou dict com 'protocolo' e, opcionalmente, 'pasta'.
    pasta: pasta com os PDFs; se omitida, usa pasta_do_cliente(r).
    """
    protocolo = _campo(r, "protocolo")
    if pasta is None:
        pasta = _pasta_do_requerimento(r)
    cartas = ler_pasta(pasta) if pasta else []
    cartas_ord = sorted(cartas, key=_chave_data)
    validas = [c for c in cartas_ord if not c.get("erro")]

    def ultimo(campo: str):
        for c in reversed(validas):
            if c.get(campo) is not None:
                return c[campo]
        return None

    avisos = []
    if not pasta or not Path(pasta).is_dir():
        avisos.append("pasta do requerimento nao encontrada")
    elif not cartas:
        avisos.append("nenhum PDF na pasta do requerimento")
    for c in cartas_ord:
        if c.get("erro"):
            avisos.append(f"{c['arquivo']}: {c['erro']}")
    nbs = sorted({c["nb"] for c in validas if c.get("nb")})
    if len(nbs) > 1:
        avisos.append("NB diferente entre cartas: " + ", ".join(nbs))

    atual = validas[-1] if validas else None
    indeferimentos = [c for c in validas if c["tipo"] == "indeferimento"]
    pericias = [c["pericia"] for c in validas if c.get("pericia")]
    return {
        "protocolo": protocolo,
        "pasta": str(pasta) if pasta else None,
        "nb": ultimo("nb"),
        "especie": {"codigo": ultimo("especie_codigo"), "nome": ultimo("especie_nome")},
        "tipo_atual": atual["tipo"] if atual else None,
        "der": ultimo("der"),
        "dib": ultimo("dib"),
        "dip": ultimo("dip"),
        "rmi": ultimo("rmi"),
        "valor": ultimo("valor"),
        "ciencia": ultimo("ciencia"),
        "emissao": ultimo("emissao"),
        "prazo_exigencia": (atual.get("prazo") if atual and atual["tipo"] == "exigencia" else None),
        "motivo_indeferimento": indeferimentos[-1].get("motivo") if indeferimentos else None,
        "pericia": pericias[-1] if pericias else None,
        "cartas": [{"arquivo": c["arquivo"], "tipo": c["tipo"], "emissao": c.get("emissao"),
                    "ciencia": c.get("ciencia"), "erro": c.get("erro")} for c in cartas_ord],
        "avisos": avisos,
    }
