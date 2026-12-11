#!/usr/bin/env python3
"""Varredor LGPD: procura dados pessoais e segredos antes do commit.

Uso:
  python ferramentas/varrer_lgpd.py              # arquivos staged (git diff --cached)
  python ferramentas/varrer_lgpd.py --staged     # o mesmo, explicito
  python ferramentas/varrer_lgpd.py CAMINHO      # arquivo ou pasta (varredura completa)

Detecta: CPF valido (com DV), NB, numero CNJ valido (com DV), e-mail, telefone BR,
tokens/chaves (sk-, AKIA, ghp_, Bearer, JWT, chave privada) e arquivos proibidos
(.env, .sessao/, storage_state, .dados/, saida/ exceto .gitkeep, *.pfx, telas.local.json, *.pdf).

Saida: arquivo:linha, tipo e valor MASCARADO. O valor achado nunca e impresso.
Codigo de saida: 0 limpo, 1 com achados, 2 erro de uso ou de git.
Excecoes (dados ficticios): ferramentas/lgpd_permitidos.txt
"""
from __future__ import annotations

import argparse
import os
import re
import subprocess
import sys
from dataclasses import dataclass
from pathlib import Path

FERRAMENTAS = Path(__file__).resolve().parent
RAIZ = FERRAMENTAS.parent
PERMITIDOS_PADRAO = FERRAMENTAS / "lgpd_permitidos.txt"
IGNORAR_PASTAS = {".git", "__pycache__", ".pytest_cache", ".venv", "venv", "node_modules"}


class ErroGit(Exception):
    pass


def so_digitos(texto: str) -> str:
    return re.sub(r"\D", "", texto)


# ---------------------------------------------------------------- validadores

def cpf_valido(digitos: str) -> bool:
    """Confere os dois digitos verificadores do CPF."""
    if len(digitos) != 11 or not digitos.isdigit() or digitos == digitos[0] * 11:
        return False
    for tamanho in (9, 10):
        soma = sum(int(digitos[i]) * (tamanho + 1 - i) for i in range(tamanho))
        dv = (soma * 10) % 11 % 10
        if dv != int(digitos[tamanho]):
            return False
    return True


def cnj_valido(numero: str) -> bool:
    """Confere o DV do numero CNJ (Res. CNJ 65/2008): DV = 98 - (base00 mod 97)."""
    d = so_digitos(numero)
    if len(d) != 20:
        return False
    base = d[:7] + d[9:]  # seq (7) + ano, segmento, tribunal, origem (11) = 18 digitos
    dv = 98 - (int(base + "00") % 97)
    return dv == int(d[7:9])


def _tel_valido(valor: str) -> bool:
    d = so_digitos(valor)
    if len(d) in (12, 13) and d.startswith("55"):  # prefixo +55
        d = d[2:]
    return len(d) in (10, 11) and int(d[:2]) >= 11


# ---------------------------------------------------------------- padroes

# Todo padrao captura o valor no grupo 1.
RE_CPF_FMT = re.compile(r"(?<![\d.])(\d{3}\.\d{3}\.\d{3}-\d{2})(?!\d)")
RE_CPF_SOLTO = re.compile(r"(?<![\d.\-/])(\d{11})(?!\d)")
RE_CPF_CTX = re.compile(r"\bcpf\b", re.IGNORECASE)
RE_NB_FMT = re.compile(r"(?<![\d.])(\d{3}\.\d{3}\.\d{3}-\d)(?!\d)")
RE_NB_SOLTO = re.compile(r"(?<![\d.\-/])(\d{10})(?!\d)")
RE_NB_CTX = re.compile(r"\b(?:NB|benef[ií]cio|requerimento)\b", re.IGNORECASE)
RE_CNJ_FMT = re.compile(r"(?<![\d.])(\d{7}-\d{2}\.\d{4}\.\d\.\d{2}\.\d{4})(?!\d)")
RE_CNJ_SOLTO = re.compile(r"(?<![\d.\-/])(\d{20})(?!\d)")
RE_CNJ_CTX = re.compile(r"\b(?:processo|cnj|autos)\b", re.IGNORECASE)
RE_EMAIL = re.compile(
    r"(?<![\w.+%-])([A-Za-z0-9._%+-]+@[A-Za-z0-9-]+(?:\.[A-Za-z0-9-]+)*\.[A-Za-z]{2,})(?![\w-])",
    re.ASCII,
)
RE_TEL = re.compile(
    r"(?<![\w.\-/+])((?:\+?55[\s.-]?)?\(?[1-9]\d\)?[\s.-]?9?\d{4}[\s.-]?\d{4})(?![\w])",
    re.ASCII,
)

# (tipo, regex) - so o grupo 1 e o valor.
TOKENS = [
    ("CHAVE PRIVADA", re.compile(r"(-----BEGIN (?:RSA |EC |DSA |OPENSSH |PGP )?PRIVATE KEY-----)")),
    ("TOKEN JWT", re.compile(r"\b(eyJ[A-Za-z0-9_-]{8,}\.eyJ[A-Za-z0-9_-]{8,}\.[A-Za-z0-9_-]{8,})")),
    ("TOKEN sk-", re.compile(r"\b(sk-[A-Za-z0-9_-]{16,})")),
    ("TOKEN AWS", re.compile(r"\b((?:AKIA|ASIA)[0-9A-Z]{16})\b")),
    ("TOKEN GitHub", re.compile(r"\b((?:gh[pousr]_[A-Za-z0-9]{36,}|github_pat_[A-Za-z0-9_]{22,}))")),
    ("TOKEN Google", re.compile(r"\b(AIza[0-9A-Za-z_-]{35})\b")),
    ("TOKEN Bearer", re.compile(r"\bBearer\s+([A-Za-z0-9._~+/-]{20,}=*)")),
]


# ---------------------------------------------------------------- excecoes

class Permitidos:
    """Valores ficticios liberados. Linha 're:' = expressao regular; demais = valor exato
    (para numeros, tambem vale a comparacao so pelos digitos)."""

    def __init__(self, linhas: list[str]):
        self.literais: set[str] = set()
        self.digitos: set[str] = set()
        self.regex: list[re.Pattern] = []
        for bruta in linhas:
            entrada = bruta.strip()
            if not entrada or entrada.startswith("#"):
                continue
            if entrada.startswith("re:"):
                self.regex.append(re.compile(entrada[3:]))
            else:
                self.literais.add(entrada)
                if so_digitos(entrada):
                    self.digitos.add(so_digitos(entrada))

    @classmethod
    def carregar(cls, caminho: Path = PERMITIDOS_PADRAO) -> "Permitidos":
        try:
            linhas = caminho.read_text(encoding="utf-8").splitlines()
        except FileNotFoundError:
            linhas = []
        return cls(linhas)

    def permite(self, valor: str) -> bool:
        if valor in self.literais:
            return True
        d = so_digitos(valor)
        if d and d in self.digitos:
            return True
        return any(r.search(valor) for r in self.regex)


# ---------------------------------------------------------------- deteccao

@dataclass
class Achado:
    arquivo: str
    linha: int  # 0 = arquivo inteiro (ex.: arquivo proibido pelo nome)
    tipo: str
    valor_mascarado: str


def mascarar(tipo: str, valor: str) -> str:
    """Troca todo caractere alfanumerico por '*' (mantem a forma: pontos, traços, @).
    Tokens mostram so os 4 primeiros caracteres (o prefixo identifica o tipo de chave)."""
    if tipo.startswith("TOKEN"):
        return valor[:4] + re.sub(r"[A-Za-z0-9]", "*", valor[4:])
    return re.sub(r"[A-Za-z0-9]", "*", valor)


def achados_na_linha(linha: str, permitidos: Permitidos | None = None) -> list[tuple[str, str]]:
    """Retorna [(tipo, valor)] da linha. Cada trecho e classificado uma vez so."""
    if permitidos is None:
        permitidos = Permitidos.carregar()
    ocupados: list[tuple[int, int]] = []
    saida: list[tuple[str, str]] = []

    def varre(regex, tipo, valido=None, contexto=None):
        if contexto is not None and not contexto.search(linha):
            return
        for m in regex.finditer(linha):
            ini, fim = m.span(1)
            if any(ini < b and fim > a for a, b in ocupados):
                continue
            valor = m.group(1)
            if valido is not None and not valido(valor):
                continue
            ocupados.append((ini, fim))
            if not permitidos.permite(valor):
                saida.append((tipo, valor))

    for tipo, regex in TOKENS:
        varre(regex, tipo)
    varre(RE_CNJ_FMT, "CNJ", cnj_valido)
    varre(RE_CNJ_SOLTO, "CNJ", cnj_valido, RE_CNJ_CTX)
    varre(RE_CPF_FMT, "CPF", lambda v: cpf_valido(so_digitos(v)))
    varre(RE_CPF_SOLTO, "CPF", lambda v: cpf_valido(v), RE_CPF_CTX)
    varre(RE_NB_FMT, "NB")
    varre(RE_NB_SOLTO, "NB", None, RE_NB_CTX)
    varre(RE_EMAIL, "E-MAIL")
    varre(RE_TEL, "TELEFONE", _tel_valido)
    return saida


def motivo_arquivo_proibido(caminho: str) -> str | None:
    """Caminho relativo ao repo. Devolve o motivo se o arquivo nao pode ir ao repo publico."""
    caminho = caminho.replace("\\", "/").strip("/")
    partes = [p for p in caminho.split("/") if p]
    if not partes:
        return None
    base = partes[-1]
    bl = base.lower()
    pastas = partes[:-1]
    if re.fullmatch(r"\.env(\..+)?", bl) and not bl.endswith(".example"):
        return "arquivo .env (segredos)"
    if bl.endswith(".env"):
        return "arquivo .env (segredos)"
    if ".sessao" in pastas:
        return ".sessao/ (sessao do navegador)"
    if ".dados" in pastas:
        return ".dados/ (banco local)"
    if "storage_state" in bl:
        return "storage_state (cookies de sessao)"
    if "saida" in pastas and caminho != "saida/.gitkeep":
        return "saida/ (dados de cliente)"
    if bl.endswith((".pfx", ".p12", ".pem", ".key")):
        return "certificado/chave privada"
    if bl == "telas.local.json":
        return "telas.local.json (ajuste local)"
    if bl.endswith(".pdf"):
        return "PDF (documento de cliente)"
    return None


def varrer_dados(nome: str, dados: bytes, permitidos: Permitidos) -> list[Achado]:
    achados: list[Achado] = []
    motivo = motivo_arquivo_proibido(nome)
    if motivo:
        achados.append(Achado(nome, 0, "ARQUIVO PROIBIDO", motivo))
    if b"\x00" in dados[:8192]:  # binario: so o nome importa
        return achados
    texto = dados.decode("utf-8", errors="replace")
    for n, linha in enumerate(texto.splitlines(), 1):
        for tipo, valor in achados_na_linha(linha, permitidos):
            achados.append(Achado(nome, n, tipo, mascarar(tipo, valor)))
    return achados


# ---------------------------------------------------------------- coleta

def _git(args: list[str], cwd: Path) -> bytes:
    try:
        r = subprocess.run(["git", *args], cwd=str(cwd), capture_output=True, check=False)
    except FileNotFoundError as e:
        raise ErroGit("git nao encontrado no PATH") from e
    if r.returncode != 0:
        raise ErroGit(r.stderr.decode("utf-8", "replace").strip() or "git falhou")
    return r.stdout


def coletar_staged(cwd: Path) -> list[tuple[str, bytes]]:
    """Conteudo do indice (o que vai para o commit), nao o do disco."""
    lista = _git(["diff", "--cached", "--name-only", "-z", "--diff-filter=ACMR"], cwd)
    pares = []
    for bruto in lista.split(b"\0"):
        if not bruto:
            continue
        nome = bruto.decode("utf-8", "replace")
        pares.append((nome, _git(["show", f":{nome}"], cwd)))
    return pares


def _nome_relativo(caminho: Path) -> str:
    try:
        return caminho.resolve().relative_to(RAIZ).as_posix()
    except ValueError:
        return caminho.as_posix()


def coletar_caminho(alvo: Path) -> list[tuple[str, bytes]]:
    arquivos: list[Path] = []
    if alvo.is_file():
        arquivos.append(alvo)
    elif alvo.is_dir():
        for dirpath, dirnames, filenames in os.walk(alvo):
            dirnames[:] = [d for d in dirnames if d not in IGNORAR_PASTAS]
            arquivos.extend(Path(dirpath) / f for f in filenames)
    else:
        raise ErroGit(f"caminho nao encontrado: {alvo}")
    pares = []
    for arq in arquivos:
        try:
            pares.append((_nome_relativo(arq), arq.read_bytes()))
        except OSError as e:
            print(f"AVISO: nao consegui ler {_nome_relativo(arq)}: {e}", file=sys.stderr)
    return pares


def varrer(pares: list[tuple[str, bytes]], permitidos: Permitidos | None = None) -> list[Achado]:
    permitidos = permitidos or Permitidos.carregar()
    achados: list[Achado] = []
    for nome, dados in pares:
        achados.extend(varrer_dados(nome, dados, permitidos))
    return achados


def imprimir(achados: list[Achado], total: int) -> None:
    if not achados:
        print(f"OK: {total} arquivo(s) varrido(s), nenhum dado pessoal ou segredo encontrado.")
        return
    print(f"BLOQUEADO: {len(achados)} achado(s) em {total} arquivo(s) varrido(s).")
    for a in achados:
        local = f"{a.arquivo}:{a.linha}" if a.linha else a.arquivo
        print(f"  {local}  {a.tipo}  {a.valor_mascarado}")
    print("Remova os dados do arquivo. Se for dado ficticio de teste, inclua o valor em "
          "ferramentas/lgpd_permitidos.txt.")


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="Varre arquivos staged ou um caminho procurando dados pessoais e segredos.")
    ap.add_argument("caminho", nargs="?", help="arquivo ou pasta (sem isso: arquivos staged)")
    ap.add_argument("--staged", action="store_true", help="varre o indice do git (padrao)")
    args = ap.parse_args(argv)
    if args.staged and args.caminho:
        ap.error("use --staged ou um caminho, nao os dois")
    try:
        if args.caminho:
            pares = coletar_caminho(Path(args.caminho))
        else:
            pares = coletar_staged(Path.cwd())
    except ErroGit as e:
        print(f"ERRO: {e}", file=sys.stderr)
        return 2
    achados = varrer(pares)
    imprimir(achados, len(pares))
    return 1 if achados else 0


if __name__ == "__main__":
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(errors="replace")
    sys.exit(main())
