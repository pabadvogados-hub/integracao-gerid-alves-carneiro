"""Requerimento normalizado + regras (status, datas, prazo de exigencia)."""
from __future__ import annotations

import re
import unicodedata
from dataclasses import asdict, dataclass, field
from datetime import date, datetime, timedelta

CAMPOS = ("protocolo", "servico", "requerente", "cpf", "status", "data_entrada",
          "ultima_atualizacao", "prazo", "unidade")


def sem_acento(s: str) -> str:
    s = unicodedata.normalize("NFKD", s or "")
    return "".join(c for c in s if not unicodedata.combining(c)).lower().strip()


def ler_data(valor) -> date | None:
    if not valor:
        return None
    if isinstance(valor, datetime):
        return valor.date()
    if isinstance(valor, date):
        return valor
    s = str(valor).strip()
    m = re.search(r"(\d{2})/(\d{2})/(\d{4})", s)
    if m:
        d, mth, a = map(int, m.groups())
        try:
            return date(a, mth, d)
        except ValueError:
            return None
    m = re.search(r"(\d{4})-(\d{2})-(\d{2})", s)
    if m:
        a, mth, d = map(int, m.groups())
        try:
            return date(a, mth, d)
        except ValueError:
            return None
    if re.fullmatch(r"\d{12,13}", s):  # epoch em ms (APIs Java)
        return datetime.fromtimestamp(int(s) / (1000 if len(s) == 13 else 1)).date()
    return None


def classificar_status(texto: str, regras: dict) -> str:
    t = sem_acento(texto)
    if not t:
        return "desconhecido"
    # ordem importa: exigencia e indeferido antes de "concluido"/"pendente" genericos
    for categoria in ("exigencia", "indeferido", "concedido", "cancelado", "concluido", "analise"):
        for termo in regras.get(categoria, []):
            if sem_acento(termo) in t:
                return categoria
    return "outro"


@dataclass
class Requerimento:
    protocolo: str
    servico: str = ""
    requerente: str = ""
    cpf: str = ""
    status: str = ""
    data_entrada: str = ""
    ultima_atualizacao: str = ""
    prazo: str = ""
    unidade: str = ""
    categoria: str = "desconhecido"
    prazo_calculado: str = ""      # DD/MM/AAAA
    prazo_estimado: bool = False   # True = nao veio da tela, foi calculado
    extras: dict = field(default_factory=dict)

    def dias_restantes(self, hoje: date | None = None) -> int | None:
        d = ler_data(self.prazo_calculado)
        if not d:
            return None
        return (d - (hoje or date.today())).days

    def to_dict(self) -> dict:
        return asdict(self)


def mapear_colunas(cabecalhos: list[str], sinonimos: dict) -> dict[int, str]:
    """indice da coluna -> campo. Casa por igualdade e depois por 'contem'."""
    resultado: dict[int, str] = {}
    usados: set[str] = set()
    norm = [sem_acento(h) for h in cabecalhos]
    for exato in (True, False):
        for campo, lista in sinonimos.items():
            if campo in usados:
                continue
            for termo in lista:
                t = sem_acento(termo)
                for i, h in enumerate(norm):
                    if i in resultado or not h:
                        continue
                    if (h == t) if exato else (t in h and len(t) >= 3):
                        resultado[i] = campo
                        usados.add(campo)
                        break
                if campo in usados:
                    break
    return resultado


def normalizar(bruto: dict, telas: dict, prazo_dias: int) -> Requerimento | None:
    """bruto = {campo: valor} ja mapeado. Devolve None se nao tiver protocolo."""
    dados = {k: (str(bruto.get(k) or "").strip()) for k in CAMPOS}
    if not dados["protocolo"]:
        return None
    extras = {k: v for k, v in bruto.items() if k not in CAMPOS}
    r = Requerimento(**dados, extras=extras)
    r.categoria = classificar_status(r.status, telas.get("status", {}))
    if r.categoria == "exigencia":
        d = ler_data(r.prazo)
        if d:
            r.prazo_calculado = d.strftime("%d/%m/%Y")
        else:
            base = ler_data(r.ultima_atualizacao) or ler_data(r.data_entrada)
            if base:
                r.prazo_calculado = (base + timedelta(days=prazo_dias)).strftime("%d/%m/%Y")
                r.prazo_estimado = True
    return r
