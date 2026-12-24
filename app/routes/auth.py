from fastapi import APIRouter, Depends, Request
from sqlalchemy import select
from sqlalchemy.orm import Session

from ..db import get_db
from ..errors import ErroNegocio
from ..models import Usuario
from ..schemas import EntrarIn
from ..security import (HASH_FALSO, chave_do_cliente, conferir_senha, criar_token, limitador, usuario_atual)

router = APIRouter(prefix="/auth", tags=["Login"])


@router.post("/entrar")
def entrar(dados: EntrarIn, request: Request, db: Session = Depends(get_db)):
    chave = chave_do_cliente(request, dados.email)
    if limitador.bloqueado(chave):
        raise ErroNegocio(429, "Muitas tentativas. Aguarde alguns minutos e tente de novo.")
    usuario = db.scalars(select(Usuario).where(Usuario.email == dados.email.strip().lower())).first()
    # confere SEMPRE um hash, mesmo sem usuário, para o tempo de resposta não revelar quem existe
    ok = conferir_senha(dados.senha, usuario.senha_hash if usuario else HASH_FALSO)
    if usuario is None or not ok:
        limitador.registrar_falha(chave)
        raise ErroNegocio(401, "E-mail ou senha incorretos.")
    limitador.zerar(chave)
    return {"token": criar_token(usuario.id), "usuario": {"nome": usuario.nome, "email": usuario.email}}


@router.get("/eu")
def eu(usuario: Usuario = Depends(usuario_atual)):
    return {"nome": usuario.nome, "email": usuario.email}
