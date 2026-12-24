"""Contrato que todo tipo de banco precisa cumprir.

Hoje só existe o PostgreSQL. Para suportar MySQL no futuro basta criar uma classe nova com
estes mesmos métodos (usando mysqldump/mysql) e registrá-la em `adaptadores/__init__.py`;
o resto do sistema (agendamento, retenção, alertas, painel) não muda.
"""
from dataclasses import dataclass
from pathlib import Path
from typing import Protocol


class ErroAdaptador(Exception):
    """Falha ao falar com o banco ou rodar uma ferramenta. A mensagem já vem pronta para o painel."""


@dataclass(frozen=True)
class Conexao:
    host: str
    porta: int
    banco: str
    usuario: str
    senha: str = ""

    def __repr__(self) -> str:  # a senha nunca aparece em logs nem em mensagens de erro
        return f"Conexao({self.usuario}@{self.host}:{self.porta}/{self.banco})"


class AdaptadorBanco(Protocol):
    def testar(self) -> str:
        """Confere conexão e permissões. Devolve a versão do servidor."""

    def contar_linhas(self, banco: str | None = None) -> dict[str, int]:
        """Linhas por tabela ('esquema.tabela' -> quantidade), no banco original ou em outro."""

    def dump(self, destino: Path) -> None:
        """Gera o arquivo de backup em `destino`."""

    def validar_arquivo(self, arquivo: Path) -> None:
        """Confere se o arquivo de backup é legível (antes de gastar tempo restaurando)."""

    def criar_banco_temporario(self) -> str:
        """Cria um banco vazio e descartável. Devolve o nome."""

    def restaurar(self, arquivo: Path, banco_temporario: str) -> list[str]:
        """Restaura o backup no banco temporário. Devolve avisos não fatais."""

    def apagar_banco_temporario(self, banco_temporario: str) -> None:
        """Apaga o banco temporário (sempre chamado, mesmo se a restauração falhar)."""
