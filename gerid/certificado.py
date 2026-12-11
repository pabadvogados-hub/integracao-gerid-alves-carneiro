"""Login no gov.br com CERTIFICADO A3 (token/cartao), sem ninguem na frente do PC.

Como funciona:
1. No gov.br o robo clica em "Seu certificado digital".
2. O Chrome pede o certificado do cliente (TLS). A politica AutoSelectCertificateForUrls (criada por
   configurar_certificado.ps1) faz o Chrome escolher sozinho o certificado da advogada.
3. O driver do token (SafeNet, GD/Starsign, Watchdata, SafeSign...) abre a janela do PIN, uma janela do
   Windows e nao da pagina. Uma thread com pywinauto acha essa janela, digita o PIN e confirma.
   O PIN fica no Gerenciador de Credenciais do Windows (keyring), nunca em arquivo.

Requisitos: o token espetado no PC, o driver do token instalado, o Google Chrome instalado e o
Windows com a sessao do usuario aberta (a janela do PIN precisa de area de trabalho).
"""
from __future__ import annotations

import logging
import re
import threading
import time

from . import config

log = logging.getLogger("gerid")

SERVICO_PIN = "gerid-token-a3"

# Titulos de janela de PIN dos drivers de token mais usados no Brasil
TITULOS_PIN = re.compile(
    r"(token logon|logon do token|verify user pin|user pin|digite o pin|introduza o pin|insira o pin|"
    r"enter pin|pin do token|pin code|senha do token|safesign|safenet|starsign|gd |watchdata|"
    r"autentica[cç][aã]o do token|smart ?card|cart[aã]o inteligente|seguran[cç]a do windows|windows security)",
    re.I,
)

BOTOES_GOVBR_CERT = [
    "#login-certificate",
    "button:has-text('Seu certificado digital')",
    "a:has-text('Seu certificado digital')",
    "button:has-text('Certificado digital')",
    "a:has-text('Certificado digital')",
]
BOTOES_ENTRAR_SISTEMA = [
    "button:has-text('Entrar com gov.br')",
    "a:has-text('Entrar com gov.br')",
    "button:has-text('Entrar com o gov.br')",
]


def salvar_pin() -> None:
    import getpass

    import keyring
    pin = getpass.getpass("PIN do token A3 (nao aparece na tela): ")
    if not pin:
        raise SystemExit("PIN vazio, nada salvo.")
    keyring.set_password(SERVICO_PIN, "pin", pin)
    print("PIN salvo no Gerenciador de Credenciais do Windows (servico 'gerid-token-a3').")


def ler_pin() -> str | None:
    try:
        import keyring
        return keyring.get_password(SERVICO_PIN, "pin")
    except Exception:
        return None


def eh_janela_de_pin(titulo: str) -> bool:
    return bool(titulo) and bool(TITULOS_PIN.search(titulo))


class DigitadorDePin(threading.Thread):
    """Fica de olho por alguns segundos; quando a janela do PIN aparece, digita e confirma (1 vez)."""

    def __init__(self, pin: str, tempo_max: int = 90):
        super().__init__(daemon=True)
        self.pin = pin
        self.tempo_max = tempo_max
        self.digitou = False
        self._parar = threading.Event()

    def parar(self) -> None:
        self._parar.set()

    def run(self) -> None:
        try:
            from pywinauto import Desktop
        except ImportError:
            log.error("pywinauto nao instalado: pip install -r requirements.txt")
            return
        fim = time.time() + self.tempo_max
        while time.time() < fim and not self._parar.is_set() and not self.digitou:
            for backend in ("win32", "uia"):
                try:
                    for janela in Desktop(backend=backend).windows(visible_only=True):
                        titulo = janela.window_text() or ""
                        if not eh_janela_de_pin(titulo):
                            continue
                        if self._digitar(janela):
                            log.info("PIN digitado na janela '%s'", titulo[:40])
                            self.digitou = True
                            return
                except Exception as e:
                    log.debug("procura janela PIN (%s): %s", backend, e)
            time.sleep(0.7)

    def _digitar(self, janela) -> bool:
        try:
            janela.set_focus()
            campos = [c for c in janela.descendants() if c.friendly_class_name() in ("Edit",)]
            if campos:
                campo = campos[-1]  # o campo de PIN costuma ser o ultimo Edit
                campo.set_focus()
                try:
                    campo.set_edit_text(self.pin)  # escreve direto no campo (mais confiavel)
                except Exception:
                    campo.type_keys("^a{BACKSPACE}", set_foreground=True)
                    campo.type_keys(_escapar(self.pin), with_spaces=True, set_foreground=True)
            else:
                janela.type_keys(_escapar(self.pin), with_spaces=True, set_foreground=True)
            janela.type_keys("{ENTER}", set_foreground=True)
            return True
        except Exception as e:
            log.debug("falha ao digitar PIN: %s", e)
            return False


def _escapar(texto: str) -> str:
    """type_keys trata + ^ % ~ ( ) { } [ ] como comandos; escapa tudo."""
    return "".join("{%s}" % c if c in "+^%~(){}[]" else c for c in texto)


def _clicar_primeiro(pagina, seletores: list[str], timeout_ms: int = 8000) -> bool:
    fim = time.time() + timeout_ms / 1000
    while time.time() < fim:
        for s in seletores:
            try:
                alvo = pagina.locator(s).first
                if alvo.count() and alvo.is_visible():
                    alvo.click()
                    return True
            except Exception:
                continue
        pagina.wait_for_timeout(400)
    return False


def logar(pagina, tempo_max_s: int = 120) -> None:
    """Faz o login por certificado na pagina atual (ja no GERID ou ja no gov.br)."""
    from .navegador import SessaoExpirada, caiu_no_login

    pin = ler_pin()
    if not pin:
        raise SessaoExpirada("PIN do token nao cadastrado. Rode: python -m gerid pin")

    if not caiu_no_login(pagina.url):
        if _clicar_primeiro(pagina, BOTOES_ENTRAR_SISTEMA, 5000):
            try:
                pagina.wait_for_url(lambda u: caiu_no_login(u), timeout=20000)
            except Exception:
                pass
    if not caiu_no_login(pagina.url):
        return  # ja estava logado

    digitador = DigitadorDePin(pin, tempo_max=tempo_max_s)
    digitador.start()
    try:
        if not _clicar_primeiro(pagina, BOTOES_GOVBR_CERT, 15000):
            raise SessaoExpirada("Nao achei o botao 'Seu certificado digital' no gov.br")
        fim = time.time() + tempo_max_s
        while time.time() < fim:
            pagina.wait_for_timeout(1000)
            if not caiu_no_login(pagina.url):
                pagina.wait_for_load_state("domcontentloaded")
                pagina.wait_for_timeout(3000)
                log.info("Login por certificado OK")
                return
            # gov.br pode pedir autorizacao de uso de dados na 1a vez
            _clicar_primeiro(pagina, ["button:has-text('Autorizar')"], 300)
        raise SessaoExpirada("Login por certificado nao terminou: token espetado? PIN certo? "
                             "certificado escolhido? (ver configurar_certificado.ps1)")
    finally:
        digitador.parar()


def argumentos_chrome() -> list[str]:
    """Janela fora da tela: o login por certificado precisa de navegador com janela (TLS + PIN)."""
    if config.MOSTRAR_NAVEGADOR:
        return []
    return ["--window-position=-32000,-32000", "--window-size=1366,900"]
