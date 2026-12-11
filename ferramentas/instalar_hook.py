#!/usr/bin/env python3
"""Instala (ou remove) o pre-commit que roda o varredor LGPD antes de cada commit.

Uso:
  python ferramentas/instalar_hook.py             # instala em .git/hooks/pre-commit
  python ferramentas/instalar_hook.py --remover   # remove (so se o hook foi instalado por este script)

Nao altera a configuracao global do git. Afeta so este repositorio (.git/hooks).
O hook usa o Python que rodou este script; se o Python mudar de lugar, rodar de novo.
Pular o hook num commit pontual (nao recomendado): git commit --no-verify
"""
from __future__ import annotations

import argparse
import os
import subprocess
import sys
from pathlib import Path

RAIZ = Path(__file__).resolve().parent.parent
VARREDOR = Path(__file__).resolve().parent / "varrer_lgpd.py"
MARCA = "# LGPD-HOOK-GERENCIADO por ferramentas/instalar_hook.py"


def caminho_hook(raiz: Path) -> Path:
    r = subprocess.run(
        ["git", "rev-parse", "--git-path", "hooks/pre-commit"],
        cwd=str(raiz), capture_output=True, text=True, check=False,
    )
    if r.returncode != 0:
        raise SystemExit(f"ERRO: {raiz} nao parece ser um repositorio git")
    p = Path(r.stdout.strip())
    return p if p.is_absolute() else raiz / p


def conteudo_hook(python: str, varredor: Path) -> str:
    return (
        "#!/bin/sh\n"
        f"{MARCA}\n"
        f'exec "{Path(python).as_posix()}" "{varredor.as_posix()}" --staged\n'
    )


def instalar(raiz: Path = RAIZ, python: str = sys.executable, varredor: Path = VARREDOR) -> int:
    hook = caminho_hook(raiz)
    if hook.exists() and MARCA not in hook.read_text(encoding="utf-8", errors="replace"):
        print(f"ERRO: ja existe um pre-commit que nao e deste script: {hook}")
        print("Nada foi alterado. Integre manualmente chamando o varredor "
              f'("{python}" "{varredor}" --staged).')
        return 1
    hook.parent.mkdir(parents=True, exist_ok=True)
    hook.write_text(conteudo_hook(python, varredor), encoding="utf-8", newline="\n")
    try:
        os.chmod(hook, 0o755)
    except OSError:
        pass
    print(f"OK: pre-commit instalado em {hook}")
    print("Teste: python ferramentas/varrer_lgpd.py --staged")
    return 0


def remover(raiz: Path = RAIZ) -> int:
    hook = caminho_hook(raiz)
    if not hook.exists():
        print("Nenhum pre-commit instalado. Nada a remover.")
        return 0
    if MARCA not in hook.read_text(encoding="utf-8", errors="replace"):
        print(f"ERRO: {hook} nao foi instalado por este script. Nada foi removido.")
        return 1
    hook.unlink()
    print(f"OK: pre-commit removido ({hook})")
    return 0


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="Instala ou remove o pre-commit do varredor LGPD.")
    ap.add_argument("--remover", action="store_true", help="remove o hook instalado por este script")
    args = ap.parse_args(argv)
    return remover() if args.remover else instalar()


if __name__ == "__main__":
    sys.exit(main())
