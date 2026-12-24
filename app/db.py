"""Banco de metadados do próprio Guardião (SQLite): cadastro dos bancos, histórico e alertas.

Não confundir com os bancos PostgreSQL que ele protege: aqui só ficam os registros do sistema.
"""
from sqlalchemy import create_engine, event
from sqlalchemy.orm import DeclarativeBase, Session, sessionmaker

from . import config

engine = create_engine(
    config.URL_BANCO,
    connect_args={"check_same_thread": False, "timeout": 30},  # o agendador usa outras threads
)


@event.listens_for(engine, "connect")
def _pragmas(conexao, _registro):
    cur = conexao.cursor()
    cur.execute("PRAGMA journal_mode=WAL")      # leitores não bloqueiam quem escreve
    cur.execute("PRAGMA foreign_keys=ON")
    cur.execute("PRAGMA busy_timeout=30000")    # espera até 30 s em vez de falhar na hora
    cur.close()


SessaoLocal = sessionmaker(bind=engine, expire_on_commit=False)


class Base(DeclarativeBase):
    pass


def get_db():
    with SessaoLocal() as db:
        yield db


def criar_tabelas() -> None:
    from . import models  # noqa: F401  (registra as tabelas em Base)

    Base.metadata.create_all(engine)


__all__ = ["engine", "SessaoLocal", "Base", "get_db", "criar_tabelas", "Session"]
