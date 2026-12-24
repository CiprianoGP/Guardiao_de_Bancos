"""Criptografia das senhas dos bancos cadastrados (Fernet = AES-128-CBC + HMAC).

Por que criptografar e não só "hashear"? Porque o Guardião precisa USAR a senha para conectar
no banco. Já a senha de login do painel é hasheada (security.py), pois só precisa ser conferida.
"""
from cryptography.fernet import Fernet, InvalidToken

from . import config

_fernet: Fernet | None = None


def _obter() -> Fernet:
    global _fernet
    if _fernet is None:
        _fernet = Fernet(config.chave_cifra())
    return _fernet


def cifrar(texto: str) -> str:
    return _obter().encrypt(texto.encode("utf-8")).decode("ascii")


def decifrar(token: str) -> str:
    try:
        return _obter().decrypt(token.encode("ascii")).decode("utf-8")
    except InvalidToken as exc:
        raise ValueError(
            "Não consegui abrir a senha guardada: a chave de criptografia mudou. "
            "Cadastre a senha do banco novamente."
        ) from exc
