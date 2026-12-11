"""Abre o navegador com a sessao salva e aplica a TRAVA ANTI-PROTOCOLO.

Trava (duas camadas):
1. Requisicoes de pagina (navegacao, fetch, XHR, download) passam por ctx.route. Qualquer POST/PUT/
   PATCH/DELETE e bloqueado, exceto:
   - fluxo do proprio gov.br (hosts de login e caminhos de token/auth/login);
   - POST cujo CAMINHO da URL case com seguranca.posts_de_consulta (buscas que a tela faz via POST).
   GET/HEAD/OPTIONS passam sempre.
2. pagina.request (APIRequestContext) NAO passa pelo ctx.route (comprovado: o POST chega ao servidor).
   Por isso extrator.py chama _permitido() antes de qualquer chamada de API. Ver tests/test_blindagem.py.
3. clicar_seguro() recusa qualquer botao/link cujo texto esteja em seguranca.textos_proibidos.
"""
from __future__ import annotations

import logging
from contextlib import contextmanager
from urllib.parse import urlparse

from playwright.sync_api import Page, sync_playwright

from . import config
from .mascara import mascarar_url
from .modelos import sem_acento

log = logging.getLogger("gerid")

METODOS_LEITURA = ("GET", "HEAD", "OPTIONS")
# segmentos EXATOS de caminho que indicam fluxo de autenticacao (nao substring: "/tokenize" nao conta)
SEGMENTOS_AUTH = frozenset({"token", "oauth", "oauth2", "auth", "refresh", "sso", "login", "logon", "callback"})

MSG_CERT = ("O site recusou o certificado A3 (ERR_BAD_SSL_CLIENT_AUTH_CERT): o certificado nao foi "
            "apresentado. Confira: token espetado, driver instalado, PIN salvo (python -m gerid pin) e o "
            "certificado escolhido pela politica do Chrome (configurar_certificado.ps1).")


class SessaoExpirada(RuntimeError):
    """O gov.br pediu login de novo: rodar 'python -m gerid login' (ou o login por certificado falhou)."""


class AcaoProibida(RuntimeError):
    """O robo tentou algo que poderia protocolar/alterar dados no INSS."""


def _url(pagina) -> str:
    try:
        return pagina.url or ""
    except Exception:  # pagina fechada no meio de uma navegacao
        return ""


def caminho_da_url(url: str) -> str:
    return (urlparse(url or "").path or "/").lower()


def caiu_no_login(url: str) -> bool:
    host = (urlparse(url or "").hostname or "").lower()
    return any(host == h or host.endswith("." + h) for h in config.HOSTS_LOGIN)


def url_de_sistema(url: str) -> bool:
    """Pagina real do sistema: http(s), com host, fora do gov.br. Pagina de erro do Chrome nao conta."""
    p = urlparse(url or "")
    return p.scheme in ("http", "https") and bool(p.hostname) and not caiu_no_login(url)


def erro_de_certificado(texto: str | None) -> bool:
    t = str(texto or "").upper()
    return "CLIENT_AUTH" in t or "CLIENT_CERT" in t


def _permitido(metodo: str, url: str, permitidos: list[str]) -> bool:
    """Decide se a requisicao pode sair. Usada pela rota do contexto E pelo extrator (pagina.request)."""
    metodo = (metodo or "").upper()
    if metodo in METODOS_LEITURA:
        return True
    if caiu_no_login(url):
        return True  # fluxo do proprio gov.br
    if metodo != "POST":
        return False  # PUT/PATCH/DELETE nunca passam (so o gov.br acima)
    caminho = caminho_da_url(url)
    if set(caminho.split("/")) & SEGMENTOS_AUTH:
        return True
    return any(p and p.lower() in caminho for p in permitidos)


def _criar_rota(permitidos: list[str], bloqueadas: list[str]):
    def _rota(route, request):
        try:
            ok = _permitido(request.method, request.url, permitidos)
        except Exception:
            ok = False
        try:
            if ok:
                route.continue_()  # o Chrome segue com o certificado de cliente normalmente
            else:
                bloqueadas.append(f"{request.method} {mascarar_url(request.url)}")
                log.warning("TRAVA: bloqueado %s %s", request.method, mascarar_url(request.url))
                route.abort()
        except Exception as e:  # requisicao ja tratada / pagina fechada
            log.debug("rota: %s", type(e).__name__)
    return _rota


@contextmanager
def abrir(telas: dict, headless: bool | None = None, travar: bool = True):
    """Contexto com (contexto, pagina). Exige sessao salva (modo govbr) ou o certificado (modo certificado)."""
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
        try:
            opcoes = dict(accept_downloads=True, locale="pt-BR", timezone_id="America/Sao_Paulo")
            if config.ARQ_SESSAO.exists():
                opcoes["storage_state"] = str(config.ARQ_SESSAO)
            if travar:
                # service worker faria requisicoes fora da rota; bloqueado enquanto a trava estiver ligada
                opcoes["service_workers"] = "block"
            ctx = nav.new_context(**opcoes)
            if travar:
                ctx.route("**/*", _criar_rota(permitidos, bloqueadas))
            pagina = ctx.new_page()
            pagina.bloqueadas = bloqueadas  # type: ignore[attr-defined]
            if por_certificado and config.GERID_URL:
                entrar(pagina)
            yield ctx, pagina
            if url_de_sistema(_url(pagina)):
                _salvar_sessao(ctx)  # cookies atualizados estendem a validade da sessao
        finally:
            nav.close()


def _salvar_sessao(ctx) -> None:
    try:
        config.PASTA_SESSAO.mkdir(parents=True, exist_ok=True)
        ctx.storage_state(path=str(config.ARQ_SESSAO))
    except Exception as e:
        log.warning("nao consegui renovar a sessao salva (%s)", type(e).__name__)


def _esperar_rede(pagina: Page, ms: int) -> None:
    try:
        pagina.wait_for_load_state("networkidle", timeout=ms)
    except Exception:
        pass


def ir_goto(pagina: Page, url: str, timeout: int = 45000) -> None:
    """goto que traduz falha de certificado de cliente em SessaoExpirada com mensagem clara."""
    try:
        pagina.goto(url, wait_until="domcontentloaded", timeout=timeout)
    except Exception as e:
        if erro_de_certificado(str(e)):
            raise SessaoExpirada(MSG_CERT) from e
        raise


def entrar(pagina: Page) -> None:
    """Abre o GERID; se a sessao caiu e o modo e certificado, loga sozinho com o A3."""
    ir_goto(pagina, config.GERID_URL, 45000)
    _esperar_rede(pagina, 10000)
    from .certificado import logar
    logar(pagina)


def ir(pagina: Page, url: str, espera: str | None = None, timeout: int = 45000) -> None:
    ir_goto(pagina, url, timeout)
    _esperar_rede(pagina, 15000)
    if caiu_no_login(_url(pagina)):
        if config.LOGIN_MODO == "certificado":
            from .certificado import logar
            logar(pagina)
            ir_goto(pagina, url, timeout)
            _esperar_rede(pagina, 15000)
            if caiu_no_login(_url(pagina)):
                raise SessaoExpirada("Depois do login por certificado o sistema voltou para o gov.br. "
                                     "Confira o certificado escolhido e o PIN.")
        else:
            raise SessaoExpirada("A sessao do gov.br expirou. Rode: python -m gerid login")
    if espera:
        pagina.wait_for_selector(espera, timeout=timeout)


def texto_proibido(texto: str, telas: dict) -> bool:
    t = sem_acento(texto)
    return any(sem_acento(p) in t for p in telas.get("seguranca", {}).get("textos_proibidos", []))


def _atributo(alvo, nome: str) -> str:
    try:
        return alvo.get_attribute(nome) or ""
    except Exception:
        return ""


def clicar_seguro(alvo, telas: dict) -> None:
    """Clica so depois de conferir o texto do elemento contra a lista proibida."""
    try:
        inner = alvo.inner_text(timeout=3000) or ""
    except Exception:
        inner = ""
    partes = [inner] + [_atributo(alvo, a) for a in ("aria-label", "title", "value", "id", "name")]
    texto = " ".join(partes)
    if texto_proibido(texto, telas):
        raise AcaoProibida(f"Clique recusado pela trava anti-protocolo: '{inner.strip()[:60]}'")
    if not texto.strip() and _atributo(alvo, "type").lower() == "submit":
        raise AcaoProibida("Clique recusado: botao de envio sem texto legivel")
    alvo.click()
