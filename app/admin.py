"""Comandos de administração.

    python -m app.admin criar-usuario      cria (ou troca a senha de) quem entra no painel
    python -m app.admin diagnostico        confere se o pg_dump/psql foram encontrados e o que está configurado
    python -m app.admin telegram-chat      descobre o seu chat_id do Telegram (depois de falar com o bot)
"""
import getpass
import os
import sys

from sqlalchemy import select

from . import config
from .adaptadores.postgres import localizar_ferramenta, versao_da_ferramenta
from .db import SessaoLocal, criar_tabelas
from .models import Usuario
from .schemas import email_valido
from .security import gerar_hash


def criar_usuario() -> int:
    criar_tabelas()
    nome = input("Seu nome: ").strip()
    email = input("E-mail (será o seu login): ").strip().lower()
    if not nome or not email_valido(email):
        print("Nome e e-mail válidos são obrigatórios.")
        return 1
    senha = getpass.getpass("Senha (mínimo 10 caracteres; não aparece enquanto digita): ")
    if len(senha) < 10:
        print("A senha precisa ter pelo menos 10 caracteres.")
        return 1
    if getpass.getpass("Repita a senha: ") != senha:
        print("As senhas não conferem.")
        return 1
    with SessaoLocal() as db:
        existente = db.scalars(select(Usuario).where(Usuario.email == email)).first()
        if existente:
            existente.nome, existente.senha_hash = nome, gerar_hash(senha)
            print("Usuário já existia: senha atualizada.")
        else:
            db.add(Usuario(nome=nome, email=email, senha_hash=gerar_hash(senha)))
            print("Usuário criado.")
        db.commit()
    return 0


def diagnostico() -> int:
    print("Ferramentas do PostgreSQL:")
    faltou = False
    for nome in ("pg_dump", "pg_restore", "psql"):
        caminho = localizar_ferramenta(nome)
        if caminho:
            print(f"  [ok]   {nome}: {versao_da_ferramenta(nome)}  ({caminho})")
        else:
            faltou = True
            print(f"  [FALTA] {nome}: não encontrado")
    if faltou:
        print("\n  Instale o PostgreSQL e adicione a pasta 'bin' ao PATH, ou defina GUARDIAO_PG_BIN no arquivo .env.")
    print("\nAlertas:")
    print("  Telegram:", "configurado" if config.TELEGRAM_TOKEN and config.TELEGRAM_CHAT else "não configurado")
    print("  E-mail:  ", "configurado" if config.SMTP_HOST and config.EMAIL_PARA else "não configurado")
    print(f"\nDados e backups ficam em: {config.DADOS}")
    return 1 if faltou else 0


def telegram_chat() -> int:
    from .servicos.alertas import buscar_chat_id

    token = config.TELEGRAM_TOKEN or getpass.getpass("Token do bot (do BotFather): ").strip()
    try:
        chats = buscar_chat_id(token)
    except Exception as exc:
        print(f"Não deu certo: {exc}")
        return 1
    if not chats:
        print("Nenhuma conversa encontrada. Abra o seu bot no Telegram, envie 'oi' e rode este comando de novo.")
        return 1
    for chat_id, nome in chats:
        print(f"  GUARDIAO_TELEGRAM_CHAT={chat_id}    ({nome})")
    return 0


COMANDOS = {"criar-usuario": criar_usuario, "diagnostico": diagnostico, "telegram-chat": telegram_chat}

if __name__ == "__main__":
    if len(sys.argv) != 2 or sys.argv[1] not in COMANDOS:
        print(__doc__)
        sys.exit(2)
    sys.exit(COMANDOS[sys.argv[1]]())
