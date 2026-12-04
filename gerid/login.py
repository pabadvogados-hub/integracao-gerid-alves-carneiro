"""Primeiro login no GERID: abre o navegador, a advogada entra com gov.br (e 2 fatores)
e a sessao fica salva em .sessao/ para as proximas consultas."""
import os
from pathlib import Path

from dotenv import load_dotenv
from playwright.sync_api import sync_playwright

RAIZ = Path(__file__).resolve().parent.parent
SESSAO = RAIZ / ".sessao" / "storage_state.json"


def main() -> None:
    load_dotenv(RAIZ / ".env")
    url = os.getenv("GERID_URL")
    if not url:
        raise SystemExit("Preencha GERID_URL no .env")
    SESSAO.parent.mkdir(exist_ok=True)
    with sync_playwright() as p:
        nav = p.chromium.launch(headless=False)
        ctx = nav.new_context()
        pagina = ctx.new_page()
        pagina.goto(url)
        input("Faca o login no navegador e, quando estiver dentro do sistema, aperte ENTER aqui... ")
        ctx.storage_state(path=str(SESSAO))
        nav.close()
    print(f"Sessao salva em {SESSAO}")


if __name__ == "__main__":
    main()
