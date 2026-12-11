"""Tabelas do GERID (INSS) no sistema do escritorio.

Plugavel: copiar para SISTEMA/backend/app/gerid_models.py. Usa o Base do sistema
(app/database.py), entao create_all() do init_db() cria as tabelas sozinho.

  gerid_requerimentos  um registro por protocolo (upsert a cada leitura)
  gerid_historico      cada mudanca de status (de -> para), com a data da leitura
  gerid_leituras       uma linha por lote recebido do robo (data, quantidade, ok)
"""
from datetime import date, datetime

from sqlalchemy import Boolean, Date, DateTime, Integer, JSON, String
from sqlalchemy.orm import Mapped, mapped_column

from .database import Base


class GeridRequerimento(Base):
    __tablename__ = "gerid_requerimentos"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    protocolo: Mapped[str] = mapped_column(String(60), unique=True, index=True)
    requerente: Mapped[str] = mapped_column(String(250), default="", index=True)
    cpf: Mapped[str] = mapped_column(String(20), default="")
    servico: Mapped[str] = mapped_column(String(250), default="")
    status: Mapped[str] = mapped_column(String(120), default="")
    # exigencia | analise | concedido | indeferido | cancelado | concluido | outro | desconhecido
    categoria: Mapped[str] = mapped_column(String(30), default="outro", index=True)
    data_entrada: Mapped[str] = mapped_column(String(30), default="")
    ultima_atualizacao: Mapped[str] = mapped_column(String(30), default="")
    # prazo da exigencia (DD/MM/AAAA no contrato, guardado como data para ordenar e filtrar)
    prazo: Mapped[date | None] = mapped_column(Date, nullable=True, index=True)
    prazo_estimado: Mapped[bool] = mapped_column(Boolean, default=False)
    unidade: Mapped[str] = mapped_column(String(120), default="")
    documentos: Mapped[list] = mapped_column(JSON, default=list)
    # ultima leitura em que o protocolo apareceu no lote
    visto_em: Mapped[datetime] = mapped_column(DateTime)
    # preenchido quando o protocolo sumiu do GERID. Nunca apagamos a linha.
    sumiu_em: Mapped[datetime | None] = mapped_column(DateTime, nullable=True, index=True)
    criado_em: Mapped[datetime] = mapped_column(DateTime)
    atualizado_em: Mapped[datetime] = mapped_column(DateTime)


class GeridHistorico(Base):
    __tablename__ = "gerid_historico"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    protocolo: Mapped[str] = mapped_column(String(60), index=True)
    de: Mapped[str] = mapped_column(String(120), default="")
    para: Mapped[str] = mapped_column(String(120), default="")
    ocorrido_em: Mapped[datetime] = mapped_column(DateTime, index=True)
    registrado_em: Mapped[datetime] = mapped_column(DateTime)


class GeridLeitura(Base):
    __tablename__ = "gerid_leituras"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    lido_em: Mapped[datetime] = mapped_column(DateTime)       # hora da leitura no robo
    recebido_em: Mapped[datetime] = mapped_column(DateTime, index=True)  # hora no sistema
    origem: Mapped[str] = mapped_column(String(40), default="gerid")
    qtd: Mapped[int] = mapped_column(Integer, default=0)
    novos: Mapped[int] = mapped_column(Integer, default=0)
    mudancas: Mapped[int] = mapped_column(Integer, default=0)
    sumiram: Mapped[int] = mapped_column(Integer, default=0)
    completo: Mapped[bool] = mapped_column(Boolean, default=True)
    # False = lote vazio ou recusado: nada foi alterado
    ok: Mapped[bool] = mapped_column(Boolean, default=True)
    mensagem: Mapped[str] = mapped_column(String(300), default="")
