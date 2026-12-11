"""Login no GERID: abre o navegador, a advogada entra com gov.br (e 2 fatores) e a sessao
fica salva em .sessao/ (fora do git). Detecta sozinho quando o login terminou."""
from __future__ import annotations

import time
from urllib.parse import urlparse

from playwright.sync_api import sync_playwright

from . import config
from .navegador import caiu_no_login


def main(espera_max_s: int = 600) -> None:
    if not config.GERID_URL:
        raise SystemExit("Preencha GERID_URL no .env")
    config.garantir_pastas()
    if config.LOGIN_MODO == "certificado":
        return testar_certificado()
    host_sistema = urlparse(config.GERID_URL).hostname or ""
    with sync_playwright() as p:
        nav = p.chromium.launch(headless=False)
        ctx = nav.new_context(locale="pt-BR", timezone_id="America/Sao_Paulo")
        pagina = ctx.new_page()
        pagina.goto(config.GERID_URL)
        print("Faca o login no navegador (gov.br + 2 fatores). Eu detecto quando terminar...")
        passou_pelo_login = caiu_no_login(pagina.url)
        inicio = time.time()
        while time.time() - inicio < espera_max_s:
            url = pagina.url
            if caiu_no_login(url):
                passou_pelo_login = True
            elif (passou_pelo_login or time.time() - inicio > 20) and (urlparse(url).hostname or "").endswith(host_sistema.split(".", 1)[-1]):
                pagina.wait_for_timeout(4000)  # deixa o sistema terminar de carregar/gerar token
                break
            pagina.wait_for_timeout(1000)
        else:
            print("Nao detectei o fim do login automaticamente.")
            input("Se ja estiver DENTRO do sistema, aperte ENTER para salvar a sessao... ")
        ctx.storage_state(path=str(config.ARQ_SESSAO))
        nav.close()
    print(f"Sessao salva em {config.ARQ_SESSAO}")


def testar_certificado() -> None:
    """Teste do login automatico com o A3, com o navegador visivel."""
    import logging
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(message)s")
    from .certificado import logar
    from .navegador import SessaoExpirada, ir_goto, url_de_sistema
    with sync_playwright() as p:
        nav = p.chromium.launch(headless=False, channel=config.NAVEGADOR_CANAL)
        try:
            ctx = nav.new_context(locale="pt-BR", timezone_id="America/Sao_Paulo")
            pagina = ctx.new_page()
            ir_goto(pagina, config.GERID_URL)
            logar(pagina)
            if not url_de_sistema(pagina.url):
                raise SessaoExpirada(f"Terminou fora do sistema: {pagina.url[:80]}")
            config.PASTA_SESSAO.mkdir(parents=True, exist_ok=True)
            ctx.storage_state(path=str(config.ARQ_SESSAO))
            print(f"Login por certificado OK. Pagina: {pagina.url}")
            pagina.wait_for_timeout(5000)
        except SessaoExpirada as e:
            print(f"Login por certificado FALHOU: {e}")
        finally:
            nav.close()


if __name__ == "__main__":
    main()
