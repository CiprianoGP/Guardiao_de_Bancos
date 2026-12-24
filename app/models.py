"""Tabelas do Guardião (SQLAlchemy 2.x com tipos)."""
from datetime import datetime, timezone

from sqlalchemy import Boolean, DateTime, Float, ForeignKey, Integer, String, Text
from sqlalchemy.orm import Mapped, mapped_column, relationship

from .db import Base

# Situações possíveis de uma execução
EM_ANDAMENTO = "EM_ANDAMENTO"
SUCESSO = "SUCESSO"                      # backup feito E restauração testada com sucesso
FALHA_BACKUP = "FALHA_BACKUP"            # não conseguiu nem gerar o backup
FALHA_RESTAURACAO = "FALHA_RESTAURACAO"  # gerou o arquivo, mas ele NÃO restaurou direito
FALHAS = (FALHA_BACKUP, FALHA_RESTAURACAO)


def agora() -> datetime:
    """Hora atual em UTC, sem fuso (todo o banco usa UTC; o painel converte para o fuso local)."""
    return datetime.now(timezone.utc).replace(tzinfo=None)


class Usuario(Base):
    __tablename__ = "usuarios"
    id: Mapped[int] = mapped_column(primary_key=True)
    nome: Mapped[str] = mapped_column(String(80))
    email: Mapped[str] = mapped_column(String(120), unique=True, index=True)
    senha_hash: Mapped[str] = mapped_column(String(200))
    criado_em: Mapped[datetime] = mapped_column(DateTime, default=agora)


class Alvo(Base):
    """Um banco de dados protegido pelo Guardião."""
    __tablename__ = "alvos"
    id: Mapped[int] = mapped_column(primary_key=True)
    nome: Mapped[str] = mapped_column(String(80), unique=True)
    tipo: Mapped[str] = mapped_column(String(20), default="postgresql")
    host: Mapped[str] = mapped_column(String(120))
    porta: Mapped[int] = mapped_column(Integer, default=5432)
    banco: Mapped[str] = mapped_column(String(63))
    usuario: Mapped[str] = mapped_column(String(63))
    senha_cifrada: Mapped[str] = mapped_column(Text)            # nunca em texto puro
    usuario_restore: Mapped[str | None] = mapped_column(String(63), nullable=True)
    senha_restore_cifrada: Mapped[str | None] = mapped_column(Text, nullable=True)
    intervalo_minutos: Mapped[int] = mapped_column(Integer, default=1440)
    retencao_qtd: Mapped[int] = mapped_column(Integer, default=7)
    tolerancia_linhas_pct: Mapped[float] = mapped_column(Float, default=0.0)
    variacao_tamanho_pct: Mapped[int] = mapped_column(Integer, default=50)
    ativo: Mapped[bool] = mapped_column(Boolean, default=True)
    criado_em: Mapped[datetime] = mapped_column(DateTime, default=agora)

    execucoes: Mapped[list["Execucao"]] = relationship(
        back_populates="alvo", cascade="all, delete-orphan", order_by="Execucao.id"
    )


class Execucao(Base):
    """Uma rodada de backup + teste de restauração."""
    __tablename__ = "execucoes"
    id: Mapped[int] = mapped_column(primary_key=True)
    alvo_id: Mapped[int] = mapped_column(ForeignKey("alvos.id", ondelete="CASCADE"), index=True)
    origem: Mapped[str] = mapped_column(String(10), default="AGENDADA")  # AGENDADA | MANUAL
    status: Mapped[str] = mapped_column(String(20), default=EM_ANDAMENTO, index=True)
    etapa: Mapped[str] = mapped_column(String(40), default="iniciando")
    iniciado_em: Mapped[datetime] = mapped_column(DateTime, default=agora, index=True)
    finalizado_em: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    arquivo: Mapped[str | None] = mapped_column(String(200), nullable=True)  # só o nome, dentro de backups/<alvo>/
    apagado: Mapped[bool] = mapped_column(Boolean, default=False)            # removido pela retenção
    tamanho_bytes: Mapped[int | None] = mapped_column(Integer, nullable=True)
    sha256: Mapped[str | None] = mapped_column(String(64), nullable=True)
    duracao_backup_s: Mapped[float | None] = mapped_column(Float, nullable=True)
    duracao_restauracao_s: Mapped[float | None] = mapped_column(Float, nullable=True)
    erro: Mapped[str | None] = mapped_column(Text, nullable=True)
    verificacao_json: Mapped[str | None] = mapped_column(Text, nullable=True)

    alvo: Mapped[Alvo] = relationship(back_populates="execucoes")


class Alerta(Base):
    __tablename__ = "alertas"
    id: Mapped[int] = mapped_column(primary_key=True)
    alvo_id: Mapped[int | None] = mapped_column(ForeignKey("alvos.id", ondelete="SET NULL"), nullable=True)
    tipo: Mapped[str] = mapped_column(String(30), index=True)
    mensagem: Mapped[str] = mapped_column(Text)
    criado_em: Mapped[datetime] = mapped_column(DateTime, default=agora, index=True)
    enviado: Mapped[bool] = mapped_column(Boolean, default=False)
    resultado: Mapped[str] = mapped_column(Text, default="")
