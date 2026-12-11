"""Checklist de implantacao do robo GERID (rodar no PC do escritorio, com o token espetado).

Uso:  python verificar.py

So CONSULTA: nao altera arquivos, registro, tarefa ou sistema. Nunca mostra o PIN nem o
conteudo do .env (so a presenca das chaves). Cada item sai como OK, AVISO ou FALTA, com o
que fazer. No fim: "PRONTO" ou a lista de pendencias. Codigo de saida 0 = pronto, 1 = pendencias.
"""
from __future__ import annotations

import hashlib
import importlib.util
import os
import re
import ssl
import subprocess
import sys
import tempfile
import urllib.error
import urllib.request
import warnings
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path

RAIZ = Path(__file__).resolve().parent
ARQ_ENV = RAIZ / ".env"
ARQ_REQUIREMENTS = RAIZ / "requirements.txt"
PASTA_SAIDA = RAIZ / "saida"
ARQ_SESSAO = RAIZ / ".sessao" / "storage_state.json"  # mesmo caminho de gerid/config.py
ARQ_SESSAO_EXPIRADA = PASTA_SAIDA / "SESSAO_EXPIRADA.txt"
SERVICO_PIN = "gerid-token-a3"  # mesmo nome usado por gerid/certificado.py
NOME_TAREFA = "GERID diario"  # mesmo nome criado por agendar_diario.ps1
POLITICA_CHROME = r"SOFTWARE\Policies\Google\Chrome\AutoSelectCertificateForUrls"
DIAS_ALERTA_CERT = 30
DIAS_ALERTA_LEITURA = 2
TIMEOUT_REDE = 10

OK, FALTA, AVISO = "OK", "FALTA", "AVISO"

# (modulo importado, nome do pacote no pip)
DEPENDENCIAS = [
    ("playwright", "playwright"),
    ("dotenv", "python-dotenv"),
    ("pytest", "pytest"),
    ("pywinauto", "pywinauto"),
    ("keyring", "keyring"),
]


@dataclass
class Item:
    nome: str
    status: str  # OK | AVISO | FALTA
    detalhe: str = ""
    como_resolver: str = ""


def rodar_oculto(cmd: list[str], timeout: int = 30) -> subprocess.CompletedProcess:
    """Executa um comando sem abrir janela de console."""
    flags = getattr(subprocess, "CREATE_NO_WINDOW", 0)
    return subprocess.run(
        cmd,
        capture_output=True,
        text=True,
        errors="replace",
        timeout=timeout,
        stdin=subprocess.DEVNULL,
        creationflags=flags,
    )


# ---------------------------------------------------------------- Python e dependencias

def check_python(versao=None) -> Item:
    versao = versao or sys.version_info
    texto = f"{versao[0]}.{versao[1]}.{versao[2]}"
    if tuple(versao[:2]) >= (3, 10):
        return Item("Python 3.10 ou mais novo", OK, f"Python {texto}")
    return Item("Python 3.10 ou mais novo", FALTA, f"Python {texto} (muito antigo)",
                "instale o Python 3.10+ em python.org, marcando 'Add python.exe to PATH'")


def check_dependencias(achar=importlib.util.find_spec) -> Item:
    faltam = []
    for modulo, pacote in DEPENDENCIAS:
        try:
            encontrado = achar(modulo) is not None
        except (ImportError, ValueError):
            encontrado = False
        if not encontrado:
            faltam.append(pacote)
    if not faltam:
        return Item("Dependencias importaveis", OK, "playwright, dotenv, pytest, pywinauto, keyring")
    return Item("Dependencias importaveis", FALTA, "faltam: " + ", ".join(faltam),
                "rode instalar.bat (ou: python -m pip install -r requirements.txt)")


# ---------------------------------------------------------------- Chrome

def caminhos_chrome_padrao() -> list[Path]:
    candidatos = []
    for var in ("PROGRAMFILES", "PROGRAMFILES(X86)", "LOCALAPPDATA"):
        base = os.environ.get(var)
        if base:
            candidatos.append(Path(base) / "Google" / "Chrome" / "Application" / "chrome.exe")
    return candidatos


def check_chrome(caminhos=None) -> Item:
    caminhos = caminhos_chrome_padrao() if caminhos is None else caminhos
    for c in caminhos:
        if Path(c).is_file():
            return Item("Google Chrome instalado", OK, str(c))
    return Item("Google Chrome instalado", FALTA, "chrome.exe nao encontrado nos caminhos padrao",
                "instale o Google Chrome (google.com/chrome). O robo usa o Chrome, nao o Edge")


# ---------------------------------------------------------------- .env

def ler_env(arq: Path = ARQ_ENV) -> dict[str, str]:
    valores: dict[str, str] = {}
    if not arq.exists():
        return valores
    for linha in arq.read_text(encoding="utf-8-sig", errors="replace").splitlines():
        linha = linha.strip()
        if not linha or linha.startswith("#") or "=" not in linha:
            continue
        chave, _, valor = linha.partition("=")
        valores[chave.strip()] = valor.strip().strip('"').strip("'")
    return valores


def check_env(arq: Path = ARQ_ENV) -> list[Item]:
    if not arq.exists():
        return [
            Item("Arquivo .env", FALTA, "nao existe",
                 "rode instalar.bat (ele cria o .env a partir do .env.example)"),
            Item("GERID_URL preenchido", FALTA, "sem .env", "depois de criar o .env, preencha GERID_URL"),
        ]
    valores = ler_env(arq)
    itens = [Item("Arquivo .env", OK, "encontrado")]
    gerid = valores.get("GERID_URL", "")
    if gerid:
        itens.append(Item("GERID_URL preenchido", OK, gerid))
    else:
        itens.append(Item("GERID_URL preenchido", FALTA, "vazio",
                          "abra o .env no Bloco de Notas e preencha GERID_URL (conferir com a advogada)"))
    if not valores.get("PASTA_CLIENTES"):
        itens.append(Item("PASTA_CLIENTES", AVISO, "vazio: o robo grava em saida/clientes",
                          "se a pasta dos clientes ja estiver sincronizada, preencha PASTA_CLIENTES no .env"))
    if not valores.get("SISTEMA_URL"):
        itens.append(Item("SISTEMA_URL", AVISO, "vazio: as leituras ficam so em saida/",
                          "preencha SISTEMA_URL e SISTEMA_TOKEN no .env para enviar ao sistema do escritorio"))
    return itens


# ---------------------------------------------------------------- PIN e politica do Chrome

def check_pin(obter_senha=None) -> Item:
    """So verifica se existe. O valor nunca e exibido."""
    try:
        if obter_senha is None:
            import keyring
            obter_senha = keyring.get_password
        valor = obter_senha(SERVICO_PIN, "pin")
    except Exception as e:  # noqa: BLE001 - so o tipo do erro, sem mensagem que possa conter dados
        return Item("PIN do token no keyring", FALTA, f"nao consegui acessar o keyring ({type(e).__name__})",
                    "confira se o keyring esta instalado (instalar.bat) e rode: python -m gerid pin")
    if valor:
        return Item("PIN do token no keyring", OK, "cadastrado (valor nao exibido)")
    return Item("PIN do token no keyring", FALTA, "nao cadastrado",
                "rode: python -m gerid pin  (digite o PIN; ele nao aparece na tela)")


def ler_politica_chrome() -> list[tuple[str, str]]:
    """Lista (hive, valor) de AutoSelectCertificateForUrls em HKLM e HKCU. So Windows."""
    import winreg

    encontrados: list[tuple[str, str]] = []
    for raiz, nome in ((winreg.HKEY_LOCAL_MACHINE, "HKLM"), (winreg.HKEY_CURRENT_USER, "HKCU")):
        try:
            with winreg.OpenKey(raiz, POLITICA_CHROME) as chave:
                i = 0
                while True:
                    try:
                        _nome_valor, dados, _tipo = winreg.EnumValue(chave, i)
                    except OSError:
                        break
                    encontrados.append((nome, str(dados)))
                    i += 1
        except OSError:
            continue
    return encontrados


def check_politica_chrome(ler=ler_politica_chrome) -> Item:
    try:
        entradas = ler()
    except ImportError:
        return Item("Politica do Chrome (certificado automatico)", AVISO, "winreg indisponivel (nao e Windows)")
    except Exception as e:  # noqa: BLE001
        return Item("Politica do Chrome (certificado automatico)", FALTA,
                    f"nao consegui ler o registro ({type(e).__name__})",
                    "rode: powershell -ExecutionPolicy Bypass -File configurar_certificado.ps1")
    regras = [(hive, v) for hive, v in entradas if "acesso.gov.br" in v.lower()]
    if regras:
        hives = sorted({hive for hive, _ in regras})
        return Item("Politica do Chrome (certificado automatico)", OK,
                    "regra para acesso.gov.br em " + " e ".join(hives))
    return Item("Politica do Chrome (certificado automatico)", FALTA,
                "nenhuma regra para acesso.gov.br no registro",
                "rode: powershell -ExecutionPolicy Bypass -File configurar_certificado.ps1 (com o token espetado)")


# ---------------------------------------------------------------- certificado A3

def listar_certificados_my() -> list[bytes]:
    """DER de todos os certificados do repositorio pessoal do Windows (store MY)."""
    return [der for der, _codigo, _confianca in ssl.enum_certificates("MY")]


def parse_not_after(texto: str) -> datetime:
    """Converte 'Dec 11 12:00:00 2027 GMT' (formato do ssl) em datetime UTC."""
    return datetime.strptime(texto, "%b %d %H:%M:%S %Y %Z").replace(tzinfo=timezone.utc)


def _cn_stdlib(rdns) -> str:
    for rdn in rdns:
        for chave, valor in rdn:
            if chave == "commonName":
                return valor
    return ""


def decodificar_cert(der: bytes) -> dict | None:
    """Retorna {cn, emissor, fim}. Usa cryptography se estiver instalado; senao, o decodificador do ssl."""
    try:
        from cryptography import x509
        from cryptography.x509.oid import NameOID
    except ImportError:
        x509 = None
    if x509 is not None:
        c = x509.load_der_x509_certificate(der)
        cns = c.subject.get_attributes_for_oid(NameOID.COMMON_NAME)
        fim = getattr(c, "not_valid_after_utc", None) or c.not_valid_after.replace(tzinfo=timezone.utc)
        return {"cn": cns[0].value if cns else "", "emissor": c.issuer.rfc4514_string(), "fim": fim}

    decodificar = getattr(getattr(ssl, "_ssl", None), "_test_decode_cert", None)
    if decodificar is None:
        return None
    fd, nome = tempfile.mkstemp(suffix=".pem")
    try:
        with os.fdopen(fd, "w", encoding="ascii") as f:
            f.write(ssl.DER_cert_to_PEM_cert(der))
        info = decodificar(nome)
    finally:
        os.unlink(nome)
    emissor = " ".join(valor for rdn in info.get("issuer", ()) for _chave, valor in rdn)
    return {"cn": _cn_stdlib(info.get("subject", ())), "emissor": emissor,
            "fim": parse_not_after(info["notAfter"])}


def thumbprints_com_chave(rodar=rodar_oculto) -> set[str]:
    """Impressoes digitais dos certificados (CurrentUser\\My) que TEM chave privada."""
    cmd = ["powershell", "-NoProfile", "-NonInteractive", "-Command",
           "Get-ChildItem Cert:\\CurrentUser\\My | Where-Object { $_.HasPrivateKey } | "
           "ForEach-Object { $_.Thumbprint }"]
    r = rodar(cmd, timeout=30)
    if r.returncode != 0:
        raise RuntimeError("powershell retornou erro")
    return {linha.strip().upper() for linha in r.stdout.splitlines()
            if re.fullmatch(r"[0-9A-Fa-f]{40}", linha.strip())}


def check_certificado(listar=listar_certificados_my, com_chave=None, decodificar=decodificar_cert,
                      agora=None) -> Item:
    nome = "Certificado ICP-Brasil com chave privada"
    agora = agora or datetime.now(timezone.utc)
    try:
        ders = listar()
    except Exception:  # noqa: BLE001
        return Item(nome, FALTA, "nao consegui ler o repositorio de certificados do Windows",
                    "confira se o Windows esta normal e se o driver do token esta instalado")
    if not ders:
        return Item(nome, FALTA, "nenhum certificado no repositorio pessoal do Windows",
                    "espete o token, confira o driver instalado e veja o certificado em certmgr.msc")

    if com_chave is None:
        try:
            com_chave = thumbprints_com_chave()
        except Exception:  # noqa: BLE001
            com_chave = None

    vencidos = sem_chave = 0
    candidatos: list[tuple[dict, str]] = []
    for der in ders:
        try:
            info = decodificar(der)
        except Exception:  # noqa: BLE001
            info = None
        if not info:
            continue
        if info["fim"] <= agora:
            vencidos += 1
            continue
        thumb = hashlib.sha1(der).hexdigest().upper()
        if com_chave is not None and thumb not in com_chave:
            sem_chave += 1
            continue
        candidatos.append((info, thumb))

    if not candidatos:
        if sem_chave:
            return Item(nome, FALTA, "ha certificado valido, mas sem chave privada",
                        "o token esta espetado? o certificado esta no token e nao so no computador?")
        if vencidos:
            return Item(nome, FALTA, "so ha certificados vencidos",
                        "a advogada precisa renovar o certificado A3")
        return Item(nome, FALTA, "nenhum certificado valido identificado",
                    "confira o token, o driver e o certificado em certmgr.msc")

    info, _thumb = max(candidatos, key=lambda par: par[0]["fim"])
    dias = (info["fim"] - agora).days
    detalhe = f"{info['cn'] or 'sem CN'} | vence {info['fim']:%d/%m/%Y} (em {dias} dias)"
    avisos = []
    if com_chave is None:
        avisos.append(("chave privada nao verificada (PowerShell indisponivel)", ""))
    if "icp-brasil" not in info["emissor"].lower():
        avisos.append(("emissor nao parece ICP-Brasil", "confira se e o certificado da advogada"))
    if dias < DIAS_ALERTA_CERT:
        avisos.append((f"vence em {dias} dias", "providenciar a renovacao do certificado A3"))
    if not avisos:
        return Item(nome, OK, detalhe)
    return Item(nome, AVISO, detalhe + " | " + "; ".join(a for a, _ in avisos),
                "; ".join(r for _, r in avisos if r))


# ---------------------------------------------------------------- Agendador

def check_tarefa(rodar=rodar_oculto) -> Item:
    nome = f"Tarefa agendada '{NOME_TAREFA}'"
    try:
        r = rodar(["schtasks", "/query", "/tn", NOME_TAREFA], timeout=20)
    except Exception as e:  # noqa: BLE001
        return Item(nome, AVISO, f"nao consegui consultar o Agendador ({type(e).__name__})",
                    "rode no PowerShell: powershell -ExecutionPolicy Bypass -File agendar_diario.ps1")
    if r.returncode == 0:
        return Item(nome, OK, "existe (07:00 e 13:00, seg-sab)")
    return Item(nome, FALTA, "nao existe",
                "rode: powershell -ExecutionPolicy Bypass -File agendar_diario.ps1")


# ---------------------------------------------------------------- sessao e leituras

def check_sessao(raiz: Path = RAIZ, agora: datetime | None = None) -> list[Item]:
    agora = agora or datetime.now()
    itens: list[Item] = []
    sessao = raiz / ".sessao" / "storage_state.json"
    if sessao.exists():
        quando = datetime.fromtimestamp(sessao.stat().st_mtime).strftime("%d/%m/%Y %H:%M")
        itens.append(Item("Sessao gov.br salva", OK, f"gravada em {quando}"))
    else:
        itens.append(Item("Sessao gov.br salva", AVISO, "ainda nao existe",
                          "rode: python -m gerid login"))

    expirada = raiz / "saida" / "SESSAO_EXPIRADA.txt"
    if expirada.exists():
        motivo = expirada.read_text(encoding="utf-8", errors="replace").strip().splitlines()
        primeira = motivo[0][:150] if motivo else ""
        itens.append(Item("Ultima execucao sem sessao expirada", FALTA,
                          f"a sessao expirou: {primeira}",
                          "rode: python -m gerid login (com o token espetado)"))

    resumos = sorted((raiz / "saida").glob("resumo_*.md"))
    if not resumos:
        itens.append(Item("Leituras feitas", AVISO, "nenhuma leitura ainda",
                          "rode: python -m gerid consultar --ver"))
        return itens
    ultimo = resumos[-1]
    try:
        data = datetime.strptime(ultimo.stem[len("resumo_"):], "%Y-%m-%d").date()
        dias = (agora.date() - data).days
    except ValueError:
        dias = None
    if dias is not None and dias > DIAS_ALERTA_LEITURA:
        itens.append(Item("Leituras feitas", AVISO, f"ultima leitura ha {dias} dias ({ultimo.name})",
                          "confira a tarefa agendada e a sessao gov.br"))
    else:
        itens.append(Item("Leituras feitas", OK, f"ultima: {ultimo.name}"))
    return itens


# ---------------------------------------------------------------- URLs

def check_url(nome: str, url: str, obrigatorio: bool, abrir=urllib.request.urlopen) -> Item:
    if not url:
        return Item(nome, FALTA if obrigatorio else AVISO, "vazio",
                    "preencha no .env" if obrigatorio else "opcional: sem ele as leituras ficam em saida/")
    try:
        req = urllib.request.Request(url, method="HEAD", headers={"User-Agent": "gerid-verificar"})
        with abrir(req, timeout=TIMEOUT_REDE) as r:
            return Item(nome, OK, f"respondeu HTTP {r.status} ({url})")
    except urllib.error.HTTPError as e:
        # 4xx significa que o servidor respondeu (o HEAD pode ser recusado); so 5xx preocupa
        if e.code < 500:
            return Item(nome, OK, f"servidor respondeu HTTP {e.code} ({url})")
        return Item(nome, AVISO, f"servidor com erro HTTP {e.code} ({url})",
                    "tente de novo depois; se persistir, avise o responsavel pelo sistema")
    except Exception as e:  # noqa: BLE001
        return Item(nome, FALTA if obrigatorio else AVISO,
                    f"nao alcancei ({type(e).__name__}) {url}",
                    "confira a internet e o endereco no .env")


# ---------------------------------------------------------------- execucao

def executar() -> list[Item]:
    env = ler_env(ARQ_ENV)
    itens: list[Item] = [check_python(), check_dependencias(), check_chrome()]
    itens += check_env(ARQ_ENV)
    itens += [check_pin(), check_politica_chrome(), check_certificado(), check_tarefa()]
    itens += check_sessao()
    itens.append(check_url("GERID acessivel", env.get("GERID_URL", ""), True))
    itens.append(check_url("Sistema do escritorio acessivel", env.get("SISTEMA_URL", ""), False))
    return itens


def imprimir(itens: list[Item]) -> int:
    for it in itens:
        print(f"[{it.status:<5}] {it.nome}")
        if it.detalhe:
            print(f"        {it.detalhe}")
        if it.status != OK and it.como_resolver:
            print(f"        -> {it.como_resolver}")
    faltas = [i for i in itens if i.status == FALTA]
    avisos = [i for i in itens if i.status == AVISO]
    print()
    if not faltas:
        extra = f" ({len(avisos)} aviso(s) acima, para conferir)" if avisos else ""
        print("PRONTO" + extra)
        return 0
    print(f"PENDENCIAS ({len(faltas)}):")
    for i in faltas:
        print(f" - {i.nome}: {i.como_resolver or i.detalhe}")
    return 1


def main() -> int:
    warnings.filterwarnings("ignore")  # avisos de bibliotecas (ex.: cryptography) nao sao da conta da advogada
    for fluxo in (sys.stdout, sys.stderr):
        try:
            fluxo.reconfigure(encoding="utf-8", errors="replace")
        except Exception:  # noqa: BLE001
            pass
    print("Verificacao da implantacao do robo GERID (so consulta, nada e alterado)\n")
    return imprimir(executar())


if __name__ == "__main__":
    sys.exit(main())
