"""Formatos de entrada da API (validados pelo Pydantic)."""
import re
from typing import Literal

from pydantic import BaseModel, Field, field_validator

from .adaptadores.validacao import validar_host, validar_identificador, validar_porta

_EMAIL = re.compile(r"^[^@\s]{1,64}@[^@\s]{1,255}\.[^@\s]{2,}$")


class EntrarIn(BaseModel):
    email: str = Field(max_length=120)
    senha: str = Field(min_length=1, max_length=200)


class AlvoIn(BaseModel):
    nome: str = Field(min_length=1, max_length=80)
    tipo: Literal["postgresql"] = "postgresql"
    host: str
    porta: int = 5432
    banco: str
    usuario: str
    senha: str | None = Field(default=None, max_length=200)            # em branco ao editar = manter a atual
    usuario_restore: str | None = None
    senha_restore: str | None = Field(default=None, max_length=200)
    intervalo_minutos: int = Field(default=1440, ge=1, le=525_600)
    retencao_qtd: int = Field(default=7, ge=1, le=365)
    tolerancia_linhas_pct: float = Field(default=0.0, ge=0, le=10)
    variacao_tamanho_pct: int = Field(default=50, ge=5, le=500)
    ativo: bool = True

    @field_validator("nome")
    @classmethod
    def _nome(cls, v: str) -> str:
        v = v.strip()
        if not v:
            raise ValueError("Dê um nome ao banco.")
        return v

    @field_validator("host")
    @classmethod
    def _host(cls, v: str) -> str:
        return validar_host(v.strip())

    @field_validator("porta")
    @classmethod
    def _porta(cls, v: int) -> int:
        return validar_porta(v)

    @field_validator("banco")
    @classmethod
    def _banco(cls, v: str) -> str:
        return validar_identificador(v.strip(), "Banco")

    @field_validator("usuario")
    @classmethod
    def _usuario(cls, v: str) -> str:
        return validar_identificador(v.strip(), "Usuário")

    @field_validator("usuario_restore")
    @classmethod
    def _usuario_restore(cls, v: str | None) -> str | None:
        v = (v or "").strip()
        return validar_identificador(v, "Usuário de restauração") if v else None

    @field_validator("senha", "senha_restore")
    @classmethod
    def _vazio_vira_none(cls, v: str | None) -> str | None:
        return v if v else None


class AtivoIn(BaseModel):
    ativo: bool


def email_valido(valor: str) -> bool:
    return bool(_EMAIL.match(valor or ""))
