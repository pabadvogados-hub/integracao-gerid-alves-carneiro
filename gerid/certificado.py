"""Login no gov.br com CERTIFICADO A3 (token/cartao), sem ninguem na frente do PC.

Como funciona:
1. No gov.br o robo clica em "Seu certificado digital".
2. O Chrome pede o certificado do cliente (TLS). A politica AutoSelectCertificateForUrls (criada por
   configurar_certificado.ps1) faz o Chrome escolher sozinho o certificado da advogada.
3. O driver do token (SafeNet, GD/Starsign, Watchdata, SafeSign...) abre a janela do PIN, uma janela do
   Windows e nao da pagina. Uma thread com pywinauto acha essa janela, confere que e um dialogo de PIN
   (nunca o navegador), preenche o campo de senha, CONFERE que o texto entrou e so entao manda Enter.
   O PIN fica no Gerenciador de Credenciais do Windows (keyring), nunca em arquivo nem em log.

Regra de seguranca: PIN errado pode bloquear o token. Por isso o PIN e enviado UMA vez por janela;
nunca e reenviado automaticamente.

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
    r"enter pin|pin do token|pin code|senha do token|safesign|safenet|starsign|watchdata|"
    r"autentica[cç][aã]o do token|smart ?card|cart[aã]o inteligente|seguran[cç]a do windows|windows security)",
    re.I,
)
# Janelas que NUNCA recebem PIN, mesmo que o titulo case (ex.: Chrome com "gov.br" no titulo)
TITULOS_NAO_ALVO = re.compile(r"(google chrome|microsoft edge|mozilla firefox|opera|brave|gov\.br|bloco de notas)", re.I)
PROCESSOS_NAO_ALVO = frozenset({
    "chrome.exe", "msedge.exe", "firefox.exe", "opera.exe", "brave.exe", "iexplore.exe",
    "python.exe", "pythonw.exe", "explorer.exe", "code.exe", "outlook.exe", "winword.exe", "excel.exe",
})
# Caracteres que o campo de senha mostra no lugar do PIN
MASCARAS = frozenset("*•●·")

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
        return keyring.get_password(SERVICO_PIN, "pin") or None
    except Exception:
        return None


def eh_janela_de_pin(titulo: str) -> bool:
    return bool(titulo) and bool(TITULOS_PIN.search(titulo))


def _alvo_valido(janela, titulo: str) -> bool:
    """Descarta navegador e outros apps mesmo que o titulo case com o padrao de PIN."""
    if TITULOS_NAO_ALVO.search(titulo or ""):
        return False
    try:
        import psutil
        nome = psutil.Process(janela.process_id()).name().lower()
    except Exception:
        return False  # sem como saber o processo: nao arrisca digitar
    return nome not in PROCESSOS_NAO_ALVO


def _eh_senha(campo) -> bool:
    """Campo de senha: UIA (IsPassword) ou win32 (ES_PASSWORD = 0x0020)."""
    try:
        elemento = getattr(getattr(campo, "element_info", None), "element", None)
        if elemento is not None:
            return bool(elemento.CurrentIsPassword)
    except Exception:
        pass
    try:
        return bool(campo.style() & 0x0020)
    except Exception:
        return False


def _campo_de_pin(janela):
    """Campo de PIN: o de senha; se nao houver marcacao de senha, so aceita o UNICO Edit visivel."""
    edits = []
    for c in janela.descendants():
        try:
            if c.friendly_class_name() != "Edit" or not (c.is_visible() and c.is_enabled()):
                continue
        except Exception:
            continue
        edits.append(c)
    senhas = [c for c in edits if _eh_senha(c)]
    if senhas:
        return senhas[-1]
    if len(edits) == 1:
        return edits[0]
    return None  # ambiguo (varios Edit sem senha): melhor nao digitar


def _texto_campo(campo) -> str | None:
    """Le o texto do campo. None = nao consegui ler (UIA sem ValuePattern)."""
    from pywinauto.controls.uiawrapper import UIAWrapper
    if isinstance(campo, UIAWrapper):
        try:
            return campo.iface_value.CurrentValue or ""
        except Exception:
            return None
    try:
        return campo.window_text() or ""
    except Exception:
        return None


def _confere(texto: str | None, pin: str) -> bool:
    if texto is None:
        return False
    if texto == pin:
        return True
    # alguns campos devolvem so as mascaras (uma por caractere)
    return len(texto) == len(pin) and set(texto) <= MASCARAS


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
        co = _com_iniciar()  # pywinauto UIA em thread precisa de COM
        try:
            self._procurar()
        except Exception as e:
            log.error("digitador de PIN parou (%s)", type(e).__name__)
        finally:
            _com_encerrar(co)

    def _procurar(self) -> None:
        try:
            from pywinauto import Desktop
        except ImportError:
            log.error("pywinauto nao instalado: pip install -r requirements.txt")
            return
        fim = time.time() + self.tempo_max
        while time.time() < fim and not self._parar.is_set() and not self.digitou:
            for backend in ("uia", "win32"):
                try:
                    janelas = Desktop(backend=backend).windows(visible_only=True)
                except Exception as e:
                    log.debug("lista de janelas (%s): %s", backend, type(e).__name__)
                    continue
                for janela in janelas:
                    try:
                        titulo = janela.window_text() or ""
                    except Exception:
                        continue
                    if not eh_janela_de_pin(titulo) or not _alvo_valido(janela, titulo):
                        continue
                    if self._tentar(janela, titulo):
                        return
            self._parar.wait(0.7)

    def _tentar(self, janela, titulo: str) -> bool:
        campo = _campo_de_pin(janela)
        if campo is None:
            log.debug("janela '%s' sem campo de PIN identificavel", titulo[:40])
            return False
        if not _digitar_pin(campo, self.pin):
            log.warning("janela do PIN achada, mas o texto NAO entrou no campo. Enter nao foi enviado.")
            return False
        if not _enviar(campo, janela):
            log.warning("nao consegui enviar Enter no campo do PIN")
            return False
        self.digitou = True
        log.info("PIN digitado e confirmado na janela '%s'", titulo[:40])
        return True


def _digitar_pin(campo, pin: str) -> bool:
    """Escreve o PIN e so devolve True se o campo confirmar o texto. Nunca loga o PIN."""
    try:
        campo.set_focus()
    except Exception:
        pass
    try:
        campo.set_edit_text(pin)  # WM_SETTEXT (win32) / ValuePattern (uia)
    except Exception as e:
        log.debug("set_edit_text indisponivel (%s)", type(e).__name__)
    if _confere(_texto_campo(campo), pin):
        return True
    try:  # 2a tentativa: limpa e digita tecla a tecla
        campo.set_focus()
        campo.type_keys("^a{BACKSPACE}", set_foreground=True)
        campo.type_keys(_escapar(pin), with_spaces=True, set_foreground=True, pause=0.02)
    except Exception as e:
        log.debug("digitacao do PIN falhou (%s)", type(e).__name__)
        return False
    return _confere(_texto_campo(campo), pin)


def _enviar(campo, janela) -> bool:
    try:
        campo.set_focus()
        campo.type_keys("{ENTER}", set_foreground=True)
    except Exception:
        return False
    fim = time.time() + 6
    while time.time() < fim:
        try:
            if not janela.is_visible():
                return True  # PIN aceito, janela fechou
        except Exception:
            return True
        time.sleep(0.3)
    log.warning("janela do PIN continua aberta apos Enter (PIN recusado ou tela extra). "
                "NAO vou tentar de novo para nao bloquear o token.")
    return True


def _com_iniciar():
    try:
        import comtypes
        comtypes.CoInitialize()
        return comtypes
    except Exception:
        return None


def _com_encerrar(comtypes) -> None:
    if comtypes is not None:
        try:
            comtypes.CoUninitialize()
        except Exception:
            pass


def _escapar(texto: str) -> str:
    """type_keys trata + ^ % ~ ( ) { } [ ] como comandos; escapa tudo."""
    return "".join("{%s}" % c if c in "+^%~(){}[]" else c for c in texto)


def _clicar_primeiro(pagina, seletores: list[str], timeout_ms: int = 8000, telas: dict | None = None) -> bool:
    """Clica no primeiro seletor visivel passando pela trava (clicar_seguro)."""
    from .navegador import clicar_seguro
    if telas is None:
        telas = config.carregar_telas()
    fim = time.time() + timeout_ms / 1000
    while time.time() < fim:
        for s in seletores:
            try:
                alvo = pagina.locator(s).first
                if alvo.count() and alvo.is_visible():
                    clicar_seguro(alvo, telas)
                    return True
            except Exception as e:
                if type(e).__name__ == "AcaoProibida":
                    raise
                continue
        pagina.wait_for_timeout(400)
    return False


def _msg_timeout(digitador: DigitadorDePin, tempo_s: int) -> str:
    if digitador.digitou:
        parte = "o PIN foi digitado e confirmado"
    else:
        parte = "o PIN NAO foi digitado (janela do token nao apareceu ou o campo nao foi achado)"
    return (f"Login por certificado nao terminou em {tempo_s}s: {parte}. Confira: token espetado, "
            "driver do token, certificado escolhido (configurar_certificado.ps1) e o PIN salvo.")


def logar(pagina, tempo_max_s: int = 120) -> None:
    """Faz o login por certificado na pagina atual (ja no GERID ou ja no gov.br).

    Devolve None quando o sistema esta logado. Qualquer falha vira SessaoExpirada com motivo.
    """
    from .navegador import SessaoExpirada, _url, caiu_no_login, erro_de_certificado, MSG_CERT, url_de_sistema

    pin = ler_pin()
    if not pin:
        raise SessaoExpirada("PIN do token nao cadastrado. Rode: python -m gerid pin")
    telas = config.carregar_telas()

    if not caiu_no_login(_url(pagina)):
        if _clicar_primeiro(pagina, BOTOES_ENTRAR_SISTEMA, 5000, telas):
            try:
                pagina.wait_for_url(lambda u: caiu_no_login(u), timeout=20000)
            except Exception:
                pass
            if not caiu_no_login(_url(pagina)):
                raise SessaoExpirada("Cliquei em 'Entrar com gov.br' mas a pagina nao foi para o gov.br")
        elif url_de_sistema(_url(pagina)):
            return  # ja estava logado no sistema
        else:
            raise SessaoExpirada(f"Pagina inesperada antes do login: {_url(pagina)[:80] or 'vazia'}")

    erros_cert: list[str] = []

    def _falha_de_rede(req):
        try:
            if erro_de_certificado(req.failure):
                erros_cert.append(req.failure)
        except Exception:
            pass

    pagina.on("requestfailed", _falha_de_rede)
    digitador = DigitadorDePin(pin, tempo_max=tempo_max_s)
    digitador.start()
    try:
        if not _clicar_primeiro(pagina, BOTOES_GOVBR_CERT, 15000, telas):
            raise SessaoExpirada("Nao achei o botao 'Seu certificado digital' no gov.br (tela nao carregou ou mudou)")
        fim = time.time() + tempo_max_s
        while time.time() < fim:
            pagina.wait_for_timeout(800)
            if erros_cert:
                raise SessaoExpirada(MSG_CERT)
            url = _url(pagina)
            if url_de_sistema(url):
                _estabilizar(pagina)
                log.info("Login por certificado OK")
                return
            if caiu_no_login(url):
                # gov.br pode pedir autorizacao de uso de dados na 1a vez (so dentro do login)
                _clicar_primeiro(pagina, ["button:has-text('Autorizar')"], 300, telas)
        raise SessaoExpirada(_msg_timeout(digitador, tempo_max_s))
    finally:
        digitador.parar()
        try:
            pagina.remove_listener("requestfailed", _falha_de_rede)
        except Exception:
            pass


def _estabilizar(pagina) -> None:
    try:
        pagina.wait_for_load_state("networkidle", timeout=15000)
    except Exception:
        pass
    pagina.wait_for_timeout(2000)


def argumentos_chrome() -> list[str]:
    """Janela fora da tela: o login por certificado precisa de navegador com janela (TLS + PIN)."""
    if config.MOSTRAR_NAVEGADOR:
        return []
    return ["--window-position=-32000,-32000", "--window-size=1366,900"]
