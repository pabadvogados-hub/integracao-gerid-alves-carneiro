"""Abre o navegador com a sessao salva e aplica a TRAVA ANTI-PROTOCOLO.

Trava:
1. Toda requisicao que altera dados (POST/PUT/PATCH/DELETE) e bloqueada, exceto as listadas em
   telas.json > seguranca.posts_de_consulta (buscas que o sistema faz via POST) e renovacao de token.
2. clicar_seguro() recusa qualquer botao/link cujo texto esteja em seguranca.textos_proibidos.
"""
from __future__ import annotations

import logging
from contextlib import contextmanager
from urllib.parse import urlparse

from playwright.sync_api import Page, sync_playwright

from . import config
from .modelos import sem_acento

log = logging.getLogger("gerid")


class SessaoExpirada(RuntimeError):
    """O gov.br pediu login de novo: rodar 'python -m gerid login'."""


class AcaoProibida(RuntimeError):
    """O robo tentou algo que poderia protocolar/alterar dados no INSS."""


def caiu_no_login(url: str) -> bool:
    host = urlparse(url).hostname or ""
    return any(host == h or host.endswith("." + h) for h in config.HOSTS_LOGIN)


def _permitido(metodo: str, url: str, permitidos: list[str]) -> bool:
    if metodo in ("GET", "HEAD", "OPTIONS"):
        return True
    if caiu_no_login(url):
        return True  # fluxo do proprio gov.br
    u = url.lower()
    if any(p in u for p in ("/token", "/oauth", "/auth/", "/refresh", "/sso", "/login", "/callback", "/logon")):
        return True
    return any(p and p.lower() in u for p in permitidos)


@contextmanager
def abrir(telas: dict, headless: bool | None = None, travar: bool = True):
    """Contexto com (contexto, pagina). Exige sessao salva."""
    por_certificado = config.LOGIN_MODO == "certificado"
    if not por_certificado and not config.ARQ_SESSAO.exists():
        raise SessaoExpirada("Nenhuma sessao salva. Rode: python -m gerid login")
    if headless is None:
        headless = not config.MOSTRAR_NAVEGADOR
    args: list[str] = []
    if por_certificado:
        from .certificado import argumentos_chrome
        headless, args = False, argumentos_chrome()  # certificado A3 precisa de janela (fica fora da tela)
    permitidos = telas.get("seguranca", {}).get("posts_de_consulta", [])
    bloqueadas: list[str] = []

    with sync_playwright() as p:
        nav = p.chromium.launch(headless=headless, channel=config.NAVEGADOR_CANAL, args=args)
        estado = str(config.ARQ_SESSAO) if config.ARQ_SESSAO.exists() else None
        ctx = nav.new_context(storage_state=estado, accept_downloads=True,
                              locale="pt-BR", timezone_id="America/Sao_Paulo")
        if travar:
            def _rota(route, request):
                if _permitido(request.method, request.url, permitidos):
                    return route.continue_()
                bloqueadas.append(f"{request.method} {request.url}")
                log.warning("TRAVA: bloqueado %s %s", request.method, request.url)
                return route.abort()
            ctx.route("**/*", _rota)
        pagina = ctx.new_page()
        pagina.bloqueadas = bloqueadas  # type: ignore[attr-defined]
        try:
            if por_certificado and config.GERID_URL:
                entrar(pagina)
            yield ctx, pagina
            # renova a sessao salva (cookies atualizados estendem a validade)
            if not caiu_no_login(pagina.url):
                ctx.storage_state(path=str(config.ARQ_SESSAO))
        finally:
            nav.close()


def entrar(pagina: Page) -> None:
    """Abre o GERID; se a sessao caiu e o modo e certificado, loga sozinho com o A3."""
    pagina.goto(config.GERID_URL, wait_until="domcontentloaded", timeout=45000)
    try:
        pagina.wait_for_load_state("networkidle", timeout=10000)
    except Exception:
        pass
    from .certificado import logar
    logar(pagina)


def ir(pagina: Page, url: str, espera: str | None = None, timeout: int = 45000) -> None:
    pagina.goto(url, wait_until="domcontentloaded", timeout=timeout)
    try:
        pagina.wait_for_load_state("networkidle", timeout=15000)
    except Exception:
        pass
    if caiu_no_login(pagina.url):
        if config.LOGIN_MODO == "certificado":
            from .certificado import logar
            logar(pagina)
            pagina.goto(url, wait_until="domcontentloaded", timeout=timeout)
        else:
            raise SessaoExpirada("A sessao do gov.br expirou. Rode: python -m gerid login")
    if espera:
        pagina.wait_for_selector(espera, timeout=timeout)


def texto_proibido(texto: str, telas: dict) -> bool:
    t = sem_acento(texto)
    return any(sem_acento(p) in t for p in telas.get("seguranca", {}).get("textos_proibidos", []))


def clicar_seguro(alvo, telas: dict) -> None:
    """Clica so depois de conferir o texto do elemento contra a lista proibida."""
    texto = (alvo.inner_text(timeout=3000) or "") + " " + (alvo.get_attribute("aria-label") or "") \
        + " " + (alvo.get_attribute("title") or "")
    if texto_proibido(texto, telas):
        raise AcaoProibida(f"Clique recusado pela trava anti-protocolo: '{texto.strip()[:60]}'")
    alvo.click()
