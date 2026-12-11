"""API do GERID (INSS) no sistema do escritorio.

Plugavel: copiar para SISTEMA/backend/app/routers/gerid_router.py e registrar
('gerid_router', 'GERID (INSS)') na lista MODULOS do main_vps.py.

Rotas:
  POST /api/gerid/sincronizar                 lote do robo (Bearer = GERID_SYNC_TOKEN)
  GET  /api/gerid/requerimentos               lista com filtros (login do sistema)
  GET  /api/gerid/resumo                      contagens, urgentes, selo da ultima leitura
  GET  /api/gerid/requerimentos/{protocolo}   um requerimento com o historico

Regras do lote:
  - upsert por protocolo; reenviar o mesmo lote nao muda nada (idempotente)
  - historico so entra quando o status realmente muda em relacao ao banco
  - protocolo que sumiu recebe sumiu_em; nunca e apagado
  - lote vazio nao altera nenhum requerimento (so registra a tentativa como ok=False)
"""
import hmac
import os
from datetime import date, datetime, timedelta
from typing import Optional

from fastapi import APIRouter, Depends, Header, HTTPException, Query
from pydantic import BaseModel, Field
from sqlalchemy import func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from ..database import get_db
from ..deps import usuario_atual
from ..gerid_models import GeridHistorico, GeridLeitura, GeridRequerimento

router = APIRouter(prefix="/api/gerid", tags=["gerid"])

CATEGORIAS = ("exigencia", "analise", "concedido", "indeferido", "cancelado",
              "concluido", "outro", "desconhecido")


def _urgente_dias() -> int:
    """Exigencia com prazo em ate N dias (vencida tambem entra). Env: GERID_URGENTE_DIAS."""
    return int(os.getenv("GERID_URGENTE_DIAS", "5"))


def _atraso_horas() -> int:
    """Ultima leitura OK mais velha que isso = atrasada. Env: GERID_ATRASO_HORAS."""
    return int(os.getenv("GERID_ATRASO_HORAS", "26"))


# ---------------------------------------------------------------- schemas do lote

class RequerimentoIn(BaseModel):
    protocolo: str = Field(min_length=1, max_length=60)
    requerente: Optional[str] = None
    cpf: Optional[str] = None
    servico: Optional[str] = None
    status: Optional[str] = None
    categoria: Optional[str] = None
    data_entrada: Optional[str] = None
    ultima_atualizacao: Optional[str] = None
    prazo: Optional[str] = None            # DD/MM/AAAA
    prazo_estimado: bool = False
    unidade: Optional[str] = None
    documentos: list[str] = Field(default_factory=list)


class MudancaIn(BaseModel):
    protocolo: str
    de: Optional[str] = None
    para: Optional[str] = None


class LoteIn(BaseModel):
    origem: str = "gerid"
    lido_em: Optional[str] = None
    completo: bool = True
    requerimentos: list[RequerimentoIn] = Field(default_factory=list, max_length=5000)
    mudancas: list[MudancaIn] = Field(default_factory=list)
    novos: list[str] = Field(default_factory=list)
    sumiram: list[str] = Field(default_factory=list)


# ---------------------------------------------------------------- auth do robo

def _checar_token_robo(authorization: Optional[str] = Header(default=None)) -> None:
    """Bearer = GERID_SYNC_TOKEN. Comparacao em tempo constante. Sem a variavel, recusa tudo."""
    esperado = os.getenv("GERID_SYNC_TOKEN", "").strip()
    if not esperado:
        raise HTTPException(503, "GERID_SYNC_TOKEN nao configurado no servidor")
    recebido = ""
    if authorization and authorization.startswith("Bearer "):
        recebido = authorization[len("Bearer "):].strip()
    if not hmac.compare_digest(recebido.encode("utf-8"), esperado.encode("utf-8")):
        raise HTTPException(401, "Token invalido")


# ---------------------------------------------------------------- helpers

def _data_br(texto: Optional[str]) -> Optional[date]:
    if not texto:
        return None
    s = str(texto).strip()
    for formato in ("%d/%m/%Y", "%Y-%m-%d"):
        try:
            return datetime.strptime(s, formato).date()
        except ValueError:
            pass
    return None


def _datetime_iso(texto: Optional[str]) -> Optional[datetime]:
    if not texto:
        return None
    try:
        return datetime.fromisoformat(texto).replace(tzinfo=None)
    except ValueError:
        return None


def _urgente(r: GeridRequerimento, hoje: date) -> bool:
    return (
        r.categoria == "exigencia"
        and r.sumiu_em is None
        and r.prazo is not None
        and r.prazo <= hoje + timedelta(days=_urgente_dias())
    )


def _iso(dt: Optional[datetime]) -> Optional[str]:
    return dt.isoformat(timespec="seconds") if dt else None


def _req_dict(r: GeridRequerimento, hoje: date) -> dict:
    return {
        "protocolo": r.protocolo,
        "requerente": r.requerente,
        "cpf": r.cpf,
        "servico": r.servico,
        "status": r.status,
        "categoria": r.categoria,
        "data_entrada": r.data_entrada,
        "ultima_atualizacao": r.ultima_atualizacao,
        "prazo": r.prazo.strftime("%d/%m/%Y") if r.prazo else None,
        "prazo_estimado": bool(r.prazo_estimado),
        "dias_para_prazo": (r.prazo - hoje).days if r.prazo else None,
        "urgente": _urgente(r, hoje),
        "unidade": r.unidade,
        "documentos": r.documentos or [],
        "visto_em": _iso(r.visto_em),
        "sumiu_em": _iso(r.sumiu_em),
    }


def _leitura_dict(l: Optional[GeridLeitura]) -> Optional[dict]:
    if l is None:
        return None
    return {
        "lido_em": _iso(l.lido_em),
        "recebido_em": _iso(l.recebido_em),
        "origem": l.origem,
        "qtd": l.qtd,
        "novos": l.novos,
        "mudancas": l.mudancas,
        "sumiram": l.sumiram,
        "completo": bool(l.completo),
        "ok": bool(l.ok),
        "mensagem": l.mensagem,
    }


# ---------------------------------------------------------------- POST do robo

@router.post("/sincronizar")
async def sincronizar(
    lote: LoteIn,
    _=Depends(_checar_token_robo),
    db: AsyncSession = Depends(get_db),
):
    agora = datetime.now()
    lido = _datetime_iso(lote.lido_em) or agora

    if not lote.requerimentos:
        # Lote vazio nao apaga, nao marca sumido e nao mexe em nada. Fica registrado como tentativa.
        db.add(GeridLeitura(
            lido_em=lido, recebido_em=agora, origem=lote.origem[:40], qtd=0,
            novos=0, mudancas=0, sumiram=0, completo=lote.completo, ok=False,
            mensagem="Lote vazio: nada foi alterado.",
        ))
        await db.commit()
        return {"ok": False, "recebidos": 0, "criados": 0, "atualizados": 0,
                "historico": 0, "sumidos": 0, "mensagem": "Lote vazio: nada foi alterado."}

    # ultimo item vence se o mesmo protocolo vier duas vezes no lote
    por_protocolo: dict[str, RequerimentoIn] = {}
    for it in lote.requerimentos:
        por_protocolo[it.protocolo.strip()] = it
    presentes = set(por_protocolo)

    existentes = {
        r.protocolo: r for r in (await db.execute(
            select(GeridRequerimento).where(GeridRequerimento.protocolo.in_(presentes))
        )).scalars()
    }

    criados = atualizados = historico = 0
    for proto, it in por_protocolo.items():
        campos = {
            "requerente": it.requerente or "",
            "cpf": it.cpf or "",
            "servico": it.servico or "",
            "status": it.status or "",
            "categoria": it.categoria or "outro",
            "data_entrada": it.data_entrada or "",
            "ultima_atualizacao": it.ultima_atualizacao or "",
            "prazo": _data_br(it.prazo),
            "prazo_estimado": bool(it.prazo_estimado),
            "unidade": it.unidade or "",
            "documentos": list(it.documentos),
        }
        reg = existentes.get(proto)
        if reg is None:
            db.add(GeridRequerimento(
                protocolo=proto, **campos, visto_em=lido, sumiu_em=None,
                criado_em=agora, atualizado_em=agora,
            ))
            criados += 1
            continue
        if reg.status != campos["status"]:
            db.add(GeridHistorico(
                protocolo=proto, de=reg.status or "", para=campos["status"],
                ocorrido_em=lido, registrado_em=agora,
            ))
            historico += 1
        for campo, valor in campos.items():
            setattr(reg, campo, valor)
        if reg.visto_em is None or lido >= reg.visto_em:
            reg.visto_em = lido
        reg.sumiu_em = None          # voltou a aparecer
        reg.atualizado_em = agora
        atualizados += 1

    # sumidos: os da lista "sumiram" + (se o lote e completo) os ativos que nao vieram
    ativos = (await db.execute(
        select(GeridRequerimento).where(GeridRequerimento.sumiu_em.is_(None))
    )).scalars().all()
    alvo = set(lote.sumiram)
    if lote.completo:
        alvo |= {r.protocolo for r in ativos}
    sumidos = 0
    for r in ativos:
        if r.protocolo in alvo and r.protocolo not in presentes:
            r.sumiu_em = lido
            r.atualizado_em = agora
            sumidos += 1

    mensagem = f"criados {criados}, atualizados {atualizados}, mudancas de status {historico}, sumidos {sumidos}"
    db.add(GeridLeitura(
        lido_em=lido, recebido_em=agora, origem=lote.origem[:40], qtd=len(por_protocolo),
        novos=criados, mudancas=historico, sumiram=sumidos, completo=lote.completo,
        ok=True, mensagem=mensagem,
    ))
    await db.commit()
    return {"ok": True, "recebidos": len(por_protocolo), "criados": criados,
            "atualizados": atualizados, "historico": historico, "sumidos": sumidos,
            "mensagem": mensagem}


# ---------------------------------------------------------------- GET (usuario do sistema)

@router.get("/requerimentos")
async def listar(
    categoria: Optional[str] = None,
    busca: Optional[str] = Query(default=None, max_length=120),
    vencendo_em: Optional[int] = Query(default=None, ge=0, le=365),
    incluir_sumidos: bool = False,
    limite: int = Query(default=500, ge=1, le=2000),
    _user=Depends(usuario_atual),
    db: AsyncSession = Depends(get_db),
):
    hoje = date.today()
    q = select(GeridRequerimento)
    if not incluir_sumidos:
        q = q.where(GeridRequerimento.sumiu_em.is_(None))
    if categoria:
        q = q.where(GeridRequerimento.categoria == categoria.strip().lower())
    if busca and busca.strip():
        termo = busca.strip().lower()
        like = f"%{termo}%"
        condicoes = [
            func.lower(GeridRequerimento.protocolo).like(like),
            func.lower(GeridRequerimento.requerente).like(like),
            func.lower(GeridRequerimento.servico).like(like),
        ]
        digitos = "".join(ch for ch in termo if ch.isdigit())
        if digitos:
            condicoes.append(GeridRequerimento.cpf.like(f"%{digitos}%"))
        q = q.where(or_(*condicoes))
    if vencendo_em is not None:
        q = q.where(
            GeridRequerimento.categoria == "exigencia",
            GeridRequerimento.prazo.is_not(None),
            GeridRequerimento.prazo <= hoje + timedelta(days=vencendo_em),
        )

    total = await db.scalar(select(func.count()).select_from(q.subquery())) or 0
    q = q.order_by(GeridRequerimento.prazo.is_(None), GeridRequerimento.prazo,
                   GeridRequerimento.protocolo).limit(limite)
    itens = (await db.execute(q)).scalars().all()
    return {"total": total, "itens": [_req_dict(r, hoje) for r in itens]}


@router.get("/resumo")
async def resumo(_user=Depends(usuario_atual), db: AsyncSession = Depends(get_db)):
    hoje = date.today()
    agora = datetime.now()
    ativos = (await db.execute(
        select(GeridRequerimento).where(GeridRequerimento.sumiu_em.is_(None))
    )).scalars().all()
    sumidos = await db.scalar(
        select(func.count()).select_from(GeridRequerimento)
        .where(GeridRequerimento.sumiu_em.is_not(None))
    ) or 0

    por_categoria = {c: 0 for c in CATEGORIAS}
    for r in ativos:
        por_categoria[r.categoria] = por_categoria.get(r.categoria, 0) + 1

    urgentes = sorted((r for r in ativos if _urgente(r, hoje)),
                      key=lambda r: (r.prazo, r.protocolo))

    ultima = (await db.execute(
        select(GeridLeitura).order_by(GeridLeitura.recebido_em.desc(), GeridLeitura.id.desc()).limit(1)
    )).scalar_one_or_none()
    ultima_ok = (await db.execute(
        select(GeridLeitura).where(GeridLeitura.ok.is_(True))
        .order_by(GeridLeitura.recebido_em.desc(), GeridLeitura.id.desc()).limit(1)
    )).scalar_one_or_none()

    horas = None
    atrasada = True
    if ultima_ok is not None:
        delta = agora - ultima_ok.recebido_em
        horas = round(delta.total_seconds() / 3600, 1)
        atrasada = delta > timedelta(hours=_atraso_horas())

    return {
        "total_ativos": len(ativos),
        "sumidos": sumidos,
        "por_categoria": por_categoria,
        "urgentes_dias": _urgente_dias(),
        "urgentes": [_req_dict(r, hoje) for r in urgentes],
        "ultima_leitura": _leitura_dict(ultima),
        "ultima_leitura_ok": _leitura_dict(ultima_ok),
        "horas_desde_ultima_leitura_ok": horas,
        "atrasada": atrasada,
        "limite_atraso_horas": _atraso_horas(),
    }


@router.get("/requerimentos/{protocolo}")
async def detalhe(protocolo: str, _user=Depends(usuario_atual), db: AsyncSession = Depends(get_db)):
    reg = await db.scalar(select(GeridRequerimento).where(GeridRequerimento.protocolo == protocolo))
    if reg is None:
        raise HTTPException(404, "Requerimento nao encontrado")
    hist = (await db.execute(
        select(GeridHistorico).where(GeridHistorico.protocolo == protocolo)
        .order_by(GeridHistorico.ocorrido_em.desc(), GeridHistorico.id.desc())
    )).scalars().all()
    return {
        **_req_dict(reg, date.today()),
        "historico": [{"de": h.de, "para": h.para, "ocorrido_em": _iso(h.ocorrido_em)} for h in hist],
    }
