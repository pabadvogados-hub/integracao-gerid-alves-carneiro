#!/usr/bin/env python3
"""Varre TODO o historico do git (git log --all -p) procurando dados pessoais e segredos.

Somente leitura: nao altera arquivos, commits, branches nem o historico.
Relata arquivo, commit, tipo e contagens. Nunca imprime o valor achado.

Uso:
  python ferramentas/varrer_historico.py
Codigo de saida: 0 sem achados, 1 com achados, 2 erro.
"""
from __future__ import annotations

import hashlib
import re
import subprocess
import sys
from collections import Counter, defaultdict
from dataclasses import dataclass, field
from pathlib import Path

FERRAMENTAS = Path(__file__).resolve().parent
RAIZ = FERRAMENTAS.parent
sys.path.insert(0, str(FERRAMENTAS))
import varrer_lgpd as lgpd  # noqa: E402

RE_HUNK = re.compile(r"^@@ -\d+(?:,\d+)? \+(\d+)")


@dataclass
class Relatorio:
    commits: set[str] = field(default_factory=set)
    arquivos: set[str] = field(default_factory=set)
    # (commit, arquivo, tipo, linha) - sem valor
    ocorrencias: list[tuple[str, str, str, int]] = field(default_factory=list)
    # tipo -> hashes dos valores distintos (so para contar, nunca para mostrar)
    valores_distintos: dict[str, set[str]] = field(default_factory=lambda: defaultdict(set))
    # (commit, arquivo, motivo)
    proibidos: list[tuple[str, str, str]] = field(default_factory=list)


def _linhas_git_log(raiz: Path):
    cmd = [
        "git", "-c", "core.quotepath=off", "log", "--all", "-p", "-U0",
        "--no-color", "--no-ext-diff", "--format=COMMIT:%H",
    ]
    try:
        proc = subprocess.Popen(cmd, cwd=str(raiz), stdout=subprocess.PIPE, stderr=subprocess.PIPE)
    except FileNotFoundError as e:
        raise RuntimeError("git nao encontrado no PATH") from e
    assert proc.stdout is not None
    for bruta in proc.stdout:
        yield bruta.decode("utf-8", errors="replace").rstrip("\r\n")
    proc.stdout.close()
    erro = proc.stderr.read().decode("utf-8", errors="replace").strip() if proc.stderr else ""
    if proc.wait() != 0:
        raise RuntimeError(erro or "git log falhou")


def analisar(raiz: Path = RAIZ, permitidos: lgpd.Permitidos | None = None) -> Relatorio:
    permitidos = permitidos or lgpd.Permitidos.carregar()
    rel = Relatorio()
    commit = ""
    arquivo: str | None = None
    em_cabecalho = False
    linha_nova = 0
    ultimo_a: str | None = None

    for lin in _linhas_git_log(raiz):
        if lin.startswith("COMMIT:"):
            commit = lin[7:15]
            rel.commits.add(commit)
            arquivo, em_cabecalho = None, False
            continue
        if lin.startswith("diff --git "):
            arquivo, em_cabecalho, ultimo_a = None, True, None
            continue
        if em_cabecalho:
            if lin.startswith("--- "):
                if lin[4:].startswith("a/"):
                    ultimo_a = lin[6:]
                continue
            if lin.startswith("+++ "):
                alvo = lin[4:]
                if alvo.startswith("b/"):
                    arquivo = alvo[2:]
                    _registrar_arquivo(rel, commit, arquivo)
                else:  # arquivo removido: registra o nome antigo
                    arquivo = None
                    if ultimo_a:
                        _registrar_arquivo(rel, commit, ultimo_a)
                continue
            if not lin.startswith("@@"):
                continue  # index, modo, rename, binario...
            em_cabecalho = False
        if lin.startswith("@@"):
            m = RE_HUNK.match(lin)
            linha_nova = int(m.group(1)) if m else 0
            continue
        if lin.startswith("+") and arquivo:
            for tipo, valor in lgpd.achados_na_linha(lin[1:], permitidos):
                rel.ocorrencias.append((commit, arquivo, tipo, linha_nova))
                digest = hashlib.sha256(valor.encode("utf-8")).hexdigest()[:16]
                rel.valores_distintos[tipo].add(digest)
            linha_nova += 1
    return rel


def _registrar_arquivo(rel: Relatorio, commit: str, nome: str) -> None:
    rel.arquivos.add(nome)
    motivo = lgpd.motivo_arquivo_proibido(nome)
    if motivo and not any(p[1] == nome and p[0] == commit for p in rel.proibidos):
        rel.proibidos.append((commit, nome, motivo))


def imprimir(rel: Relatorio) -> None:
    print(f"Commits analisados: {len(rel.commits)}")
    print(f"Arquivos distintos no historico: {len(rel.arquivos)}")
    print(f"Ocorrencias de dado pessoal/segredo (linhas adicionadas): {len(rel.ocorrencias)}")
    for tipo in sorted({t for _, _, t, _ in rel.ocorrencias}):
        n_ocor = sum(1 for o in rel.ocorrencias if o[2] == tipo)
        print(f"  {tipo}: {n_ocor} ocorrencia(s), {len(rel.valores_distintos[tipo])} valor(es) distinto(s)")
    print(f"Arquivos proibidos que passaram pelo historico: {len(rel.proibidos)}")
    for commit, nome, motivo in rel.proibidos:
        print(f"  {commit}  {nome}  ({motivo})")

    if rel.ocorrencias:
        print("Detalhe por commit, arquivo e tipo (sem valores):")
        agrup = Counter((c, a, t) for c, a, t, _ in rel.ocorrencias)
        for (c, a, t), n in sorted(agrup.items()):
            print(f"  {c}  {a}  {t}  x{n}")
    if not rel.ocorrencias and not rel.proibidos:
        print("OK: nenhum dado pessoal, segredo ou arquivo proibido no historico.")
    else:
        print("Atencao: achados no historico continuam publicos no GitHub mesmo se removidos depois.")


def main() -> int:
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(errors="replace")
    try:
        rel = analisar()
    except RuntimeError as e:
        print(f"ERRO: {e}", file=sys.stderr)
        return 2
    imprimir(rel)
    return 1 if (rel.ocorrencias or rel.proibidos) else 0


if __name__ == "__main__":
    sys.exit(main())
