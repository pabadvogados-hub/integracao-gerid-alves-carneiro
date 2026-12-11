"""Saude da rotina GERID: estado gravado em saida/saude.json a cada rodada.

Como chamar (em gerid/__main__.py, dentro de rodar):
    from . import saude
    saude.registrar_execucao(False, "sessao expirada", 0)   # antes de cada return de erro
    saude.registrar_execucao(True, "", len(reqs))            # ao fim da leitura com sucesso
    s = saude.avaliar()                                      # estado atual
    saude.gravar(s)                                          # grava saida/saude.json
    lote["saude"] = s                                        # vai no lote enviado ao sistema

Nao usa subprocess. O certificado A3 e lido pelo repositorio do Windows (ssl.enum_certificates).
Nada aqui grava CPF: o titular sai do CN sem os digitos.
"""
from __future__ import annotations

import json
import logging
import os
import re
import shutil
import ssl
import warnings
from datetime import datetime, timedelta, timezone
from pathlib import Path

from . import config

log = logging.getLogger("gerid")

MAX_HISTORICO = 500
LIMITE_SEM_LEITURA_H = 26
LIMITE_FALHAS_SEGUIDAS = 3
LIMITE_CERT_DIAS = 30
LIMITE_PENDENTE_DIAS = 1
LIMITE_DISCO_GB = 2.0


def _arq_execucoes() -> Path:
    return config.PASTA_DADOS / "execucoes.json"


def _arq_saude() -> Path:
    return config.PASTA_SAIDA / "saude.json"


def _gravar_json(arq: Path, dados) -> None:
    arq.parent.mkdir(parents=True, exist_ok=True)
    tmp = arq.with_name(arq.name + ".tmp")
    tmp.write_text(json.dumps(dados, ensure_ascii=False, indent=2), encoding="utf-8")
    os.replace(tmp, arq)


def _ler_execucoes() -> list[dict]:
    arq = _arq_execucoes()
    if not arq.exists():
        return []
    try:
        dados = json.loads(arq.read_text(encoding="utf-8"))
        return dados if isinstance(dados, list) else []
    except (OSError, ValueError) as e:
        log.warning("execucoes.json ilegivel (%s): historico reiniciado", e)
        return []


def _parse_quando(texto) -> datetime | None:
    try:
        return datetime.fromisoformat(str(texto))
    except (TypeError, ValueError):
        return None


def registrar_execucao(ok: bool, motivo: str = "", qtd: int = 0) -> None:
    """Acrescenta uma rodada em .dados/execucoes.json (mantem as ultimas MAX_HISTORICO)."""
    entradas = _ler_execucoes()
    entradas.append({
        "quando": datetime.now().isoformat(timespec="seconds"),
        "ok": bool(ok),
        "motivo": str(motivo)[:300],
        "qtd": int(qtd),
    })
    _gravar_json(_arq_execucoes(), entradas[-MAX_HISTORICO:])


def _historico_pelos_logs(agora: datetime) -> tuple[datetime | None, int]:
    """Usado quando ainda nao ha execucoes.json: le logs/gerid_AAAA-MM.log (mes atual e anterior).

    Linha 'Resumo:' = leitura ok (zera as falhas). Linha ERROR = rodada com falha.
    """
    primeiro_dia = agora.replace(day=1)
    meses = {primeiro_dia, (primeiro_dia - timedelta(days=1)).replace(day=1)}
    ultima, falhas = None, 0
    for mes in sorted(meses):
        arq = config.RAIZ / "logs" / f"gerid_{mes:%Y-%m}.log"
        if not arq.exists():
            continue
        for linha in arq.read_text(encoding="utf-8", errors="replace").splitlines():
            if " ERROR " in linha:
                falhas += 1
            elif "Resumo:" in linha:
                falhas = 0
                try:
                    ultima = datetime.strptime(linha[:19], "%Y-%m-%d %H:%M:%S")
                except ValueError:
                    pass
    return ultima, falhas


def _atributo(nome, oid) -> str:
    attrs = nome.get_attributes_for_oid(oid)
    return str(attrs[0].value) if attrs else ""


def _titular_sem_cpf(cn: str) -> str:
    """'FULANO DE TAL:12345678901' -> 'FULANO DE TAL'."""
    parte = cn.split(":")[0]
    return re.sub(r"[\d.\-/]+", "", parte).strip(" :")


def _parece_icp(cn: str, emissor_cn: str) -> bool:
    return bool(re.search(r":\s*\d{11}\b", cn)) or "icp" in emissor_cn.lower()


def certificado_a3() -> dict:
    """Certificado de assinatura do repositorio MY do Windows (token A3 precisa estar espetado).

    Se CERT_CN estiver no .env, so considera certificados cujo CN contem esse texto.
    Sem CERT_CN, usa o de validade mais longa e marca 'ambiguo' quando ha mais de um titular.
    """
    vazio = {"disponivel": False, "titular": None, "emissor": None, "validade": None,
             "dias_para_vencer": None, "ambiguo": False, "motivo": ""}
    try:
        from cryptography import x509
        from cryptography.x509.oid import NameOID
    except ImportError:
        return {**vazio, "motivo": "biblioteca cryptography nao instalada"}
    try:
        entradas = ssl.enum_certificates("MY")
    except (AttributeError, OSError) as e:
        return {**vazio, "motivo": f"repositorio de certificados indisponivel ({type(e).__name__})"}

    filtro = os.getenv("CERT_CN", "").strip().lower()
    candidatos = []
    for der, tipo, _confianca in entradas:
        if tipo != "x509_asn":
            continue
        try:
            with warnings.catch_warnings():
                warnings.simplefilter("ignore")  # serial negativo de alguns certificados do Windows
                cert = x509.load_der_x509_certificate(der)
        except ValueError:
            continue
        cn = _atributo(cert.subject, NameOID.COMMON_NAME)
        if filtro and filtro not in cn.lower():
            continue
        candidatos.append((cert, cn))
    if not candidatos:
        motivo = "nenhum certificado com CERT_CN no repositorio" if filtro else "nenhum certificado no repositorio"
        return {**vazio, "motivo": motivo + " (token A3 espetado?)"}
    if not filtro:
        # sem CERT_CN: prefere certificado com cara de ICP-Brasil (CN 'NOME:CPF' ou emissor ICP)
        candidatos = [c for c in candidatos if _parece_icp(c[1], _atributo(c[0].issuer, NameOID.COMMON_NAME))]
        if not candidatos:
            return {**vazio, "motivo": "nenhum certificado ICP-Brasil no repositorio (token A3 espetado? definir CERT_CN)"}

    def _validade(cert) -> datetime:
        if hasattr(cert, "not_valid_after_utc"):
            return cert.not_valid_after_utc
        return cert.not_valid_after.replace(tzinfo=timezone.utc)

    cert, cn = max(candidatos, key=lambda c: _validade(c[0]))
    agora = datetime.now(timezone.utc)
    titulares = {_titular_sem_cpf(c[1]) for c in candidatos}
    emissor = _atributo(cert.issuer, NameOID.COMMON_NAME) or _atributo(cert.issuer, NameOID.ORGANIZATION_NAME)
    validade = _validade(cert)
    return {
        "disponivel": True,
        "titular": _titular_sem_cpf(cn),
        "emissor": emissor,
        "validade": validade.strftime("%d/%m/%Y"),
        "dias_para_vencer": (validade - agora).days,
        "ambiguo": not filtro and len(titulares) > 1,
        "motivo": "",
    }


def espaco_disco() -> dict:
    """Espaco livre na PASTA_CLIENTES (ou em saida/ se ela estiver vazia). Sem caminho na saida."""
    alvo = Path(config.PASTA_CLIENTES) if config.PASTA_CLIENTES else config.PASTA_SAIDA
    while not alvo.exists() and alvo.parent != alvo:
        alvo = alvo.parent
    try:
        uso = shutil.disk_usage(alvo)
    except OSError as e:
        return {"livre_gb": None, "total_gb": None, "percentual_livre": None, "erro": str(e)}
    return {
        "livre_gb": round(uso.free / 1e9, 1),
        "total_gb": round(uso.total / 1e9, 1),
        "percentual_livre": round(uso.free * 100 / uso.total, 1) if uso.total else 0.0,
        "erro": "",
    }


def lotes_pendentes(agora: datetime) -> dict:
    """saida/lote_PENDENTE_AAAA-MM-DD.json ainda nao recebidos pelo sistema."""
    arquivos = sorted(config.PASTA_SAIDA.glob("lote_PENDENTE_*.json"))
    datas = []
    for arq in arquivos:
        try:
            datas.append(datetime.strptime(arq.stem.replace("lote_PENDENTE_", ""), "%Y-%m-%d"))
        except ValueError:
            datas.append(datetime.fromtimestamp(arq.stat().st_mtime))
    if not datas:
        return {"quantidade": 0, "mais_antigo": None, "dias_mais_antigo": None}
    antigo = min(datas)
    return {
        "quantidade": len(datas),
        "mais_antigo": antigo.strftime("%Y-%m-%d"),
        "dias_mais_antigo": (agora.date() - antigo.date()).days,
    }


def avaliar(agora: datetime | None = None) -> dict:
    """Calcula o estado de saude. Nao grava nada (use gravar)."""
    agora = agora or datetime.now()
    criticos: list[str] = []
    atencao: list[str] = []

    execucoes = _ler_execucoes()
    if execucoes:
        fonte = "execucoes.json"
        oks = [e for e in execucoes if e.get("ok")]
        ultima = _parse_quando(oks[-1].get("quando")) if oks else None
        falhas = 0
        for e in reversed(execucoes):
            if e.get("ok"):
                break
            falhas += 1
    else:
        ultima, falhas = _historico_pelos_logs(agora)
        fonte = "logs" if ultima or falhas else "nenhum"

    horas = round((agora - ultima).total_seconds() / 3600, 1) if ultima else None
    if horas is None:
        atencao.append("nenhuma leitura bem-sucedida registrada ainda")
    elif horas > LIMITE_SEM_LEITURA_H:
        criticos.append(f"sem leitura bem-sucedida ha {horas:.0f}h (limite {LIMITE_SEM_LEITURA_H}h)")
    if falhas >= LIMITE_FALHAS_SEGUIDAS:
        criticos.append(f"{falhas} rodadas com falha seguidas")

    cert = certificado_a3()
    if not cert["disponivel"]:
        atencao.append(f"certificado A3 nao lido: {cert['motivo']}")
    elif cert["dias_para_vencer"] < 0:
        criticos.append("certificado A3 VENCIDO")
    elif cert["dias_para_vencer"] < LIMITE_CERT_DIAS:
        atencao.append(f"certificado A3 vence em {cert['dias_para_vencer']} dias ({cert['validade']})")
    if cert.get("ambiguo"):
        atencao.append("mais de um certificado no repositorio e CERT_CN nao configurado")

    pend = lotes_pendentes(agora)
    if pend["dias_mais_antigo"] is not None and pend["dias_mais_antigo"] > LIMITE_PENDENTE_DIAS:
        atencao.append(f"{pend['quantidade']} lote(s) pendente(s) ha {pend['dias_mais_antigo']} dias: rodar 'reenviar'")

    disco = espaco_disco()
    if disco["livre_gb"] is not None and disco["livre_gb"] < LIMITE_DISCO_GB:
        atencao.append(f"pouco espaco em disco: {disco['livre_gb']} GB livres")

    nivel = "critico" if criticos else "atencao" if atencao else "ok"
    return {
        "nivel": nivel,
        "alertas": criticos + atencao,
        "gerado_em": agora.isoformat(timespec="seconds"),
        "ultima_leitura_ok": ultima.isoformat(timespec="seconds") if ultima else None,
        "horas_desde_ultima": horas,
        "leituras_falhas_seguidas": falhas,
        "fonte_historico": fonte,
        "certificado_a3": cert,
        "lotes_pendentes": pend,
        "disco": disco,
    }


def gravar(estado: dict) -> Path:
    """Grava saida/saude.json (sobrescreve a cada rodada)."""
    arq = _arq_saude()
    _gravar_json(arq, estado)
    return arq
