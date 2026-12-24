"""Fábrica de adaptadores: escolhe a classe certa pelo tipo de banco cadastrado."""
from ..crypto import decifrar
from ..models import Alvo
from .base import AdaptadorBanco, Conexao, ErroAdaptador
from .postgres import AdaptadorPostgres

TIPOS_SUPORTADOS = ("postgresql",)  # para somar MySQL: criar adaptadores/mysql.py e incluir aqui


def adaptador_do_alvo(alvo: Alvo) -> AdaptadorBanco:
    if alvo.tipo != "postgresql":
        raise ErroAdaptador(f"Tipo de banco ainda não suportado: {alvo.tipo}")
    senha = decifrar(alvo.senha_cifrada)
    principal = Conexao(alvo.host, alvo.porta, alvo.banco, alvo.usuario, senha)
    if alvo.usuario_restore:
        senha_r = decifrar(alvo.senha_restore_cifrada) if alvo.senha_restore_cifrada else senha
        restauracao = Conexao(alvo.host, alvo.porta, "postgres", alvo.usuario_restore, senha_r)
    else:
        restauracao = Conexao(alvo.host, alvo.porta, "postgres", alvo.usuario, senha)
    return AdaptadorPostgres(principal, restauracao)


__all__ = ["adaptador_do_alvo", "AdaptadorBanco", "Conexao", "ErroAdaptador", "TIPOS_SUPORTADOS"]
