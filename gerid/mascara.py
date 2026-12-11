"""Mascara dados pessoais antes de qualquer coisa ir para arquivo de mapeamento (repo e publico)."""
from __future__ import annotations

import re

_CPF = re.compile(r"\b\d{3}\.?\d{3}\.?\d{3}-?\d{2}\b")
_EMAIL = re.compile(r"[\w.+-]+@[\w-]+\.[\w.]+")
_NUM_LONGO = re.compile(r"\d{5,}")
_DATA = re.compile(r"\b\d{2}/\d{2}/\d{4}\b")


def mascarar_texto(valor: str) -> str:
    if not valor:
        return valor
    v = _EMAIL.sub("<email>", valor)
    v = _CPF.sub("<cpf>", v)
    v = _DATA.sub("<data>", v)
    v = _NUM_LONGO.sub(lambda m: "9" * len(m.group()), v)
    return v


def mascarar_url(url: str) -> str:
    """Troca ids/numeros do caminho e valores de query por marcadores, preservando a forma."""
    base, _, query = url.partition("?")
    base = re.sub(r"/\d{3,}(?=/|$)", "/{id}", base)
    base = re.sub(r"/[0-9a-f]{8}-[0-9a-f-]{27,}(?=/|$)", "/{uuid}", base, flags=re.I)
    if query:
        partes = []
        for par in query.split("&"):
            k, _, _v = par.partition("=")
            partes.append(f"{k}=…")
        base += "?" + "&".join(partes)
    return base


def estrutura(obj, profundidade: int = 0, limite: int = 4):
    """Devolve so o 'esqueleto' do JSON (chaves e tipos) com um exemplo mascarado."""
    if profundidade > limite:
        return "…"
    if isinstance(obj, dict):
        return {k: estrutura(v, profundidade + 1, limite) for k, v in list(obj.items())[:40]}
    if isinstance(obj, list):
        return [estrutura(obj[0], profundidade + 1, limite), f"(lista com {len(obj)})"] if obj else []
    if isinstance(obj, str):
        return "str: " + mascarar_texto(obj)[:40]
    if isinstance(obj, bool):
        return "bool"
    if isinstance(obj, (int, float)):
        return "num"
    return type(obj).__name__
