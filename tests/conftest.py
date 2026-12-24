"""Preparação dos testes. As variáveis de ambiente PRECISAM ser definidas antes de importar o app."""
import os
import shutil
import tempfile
from pathlib import Path

import pytest

_PASTA = tempfile.mkdtemp(prefix="guardiao_testes_")
os.environ["GUARDIAO_SEM_ENV"] = "1"          # ignora o .env real de quem roda os testes
os.environ["GUARDIAO_DADOS"] = _PASTA
os.environ["GUARDIAO_AGENDADOR"] = "0"        # sem thread de agendamento nos testes
os.environ["GUARDIAO_PBKDF2"] = "1000"        # senha rápida só nos testes
os.environ["GUARDIAO_SEGREDO"] = "segredo-de-teste-com-mais-de-trinta-e-dois-caracteres"
from cryptography.fernet import Fernet  # noqa: E402

os.environ["GUARDIAO_CHAVE"] = Fernet.generate_key().decode()
for var in ("GUARDIAO_TELEGRAM_TOKEN", "GUARDIAO_TELEGRAM_CHAT", "GUARDIAO_SMTP_HOST", "GUARDIAO_EMAIL_PARA"):
    os.environ.pop(var, None)

from fastapi.testclient import TestClient  # noqa: E402

from app import config  # noqa: E402
from app.crypto import cifrar  # noqa: E402
from app.db import SessaoLocal  # noqa: E402
from app.main import app  # noqa: E402
from app.models import Alerta, Alvo, Execucao, Usuario  # noqa: E402
from app.security import gerar_hash, limitador  # noqa: E402
from app.servicos import alertas, backup  # noqa: E402


@pytest.fixture(scope="session")
def cliente():
    with TestClient(app) as c:
        yield c


@pytest.fixture(autouse=True)
def limpar(cliente):
    """Cada teste começa com histórico, bancos e alertas vazios (os usuários permanecem)."""
    yield
    with SessaoLocal() as db:
        for modelo in (Alerta, Execucao, Alvo):
            db.query(modelo).delete()
        db.commit()
    shutil.rmtree(config.BACKUPS, ignore_errors=True)
    config.BACKUPS.mkdir(parents=True, exist_ok=True)
    limitador._falhas.clear()
    alertas.definir_canais(None)


@pytest.fixture
def db():
    with SessaoLocal() as sessao:
        yield sessao


@pytest.fixture
def auth(cliente, db):
    """Cabeçalhos de um administrador logado."""
    if not db.query(Usuario).filter_by(email="admin@teste.com").first():
        db.add(Usuario(nome="Admin", email="admin@teste.com", senha_hash=gerar_hash("senha-de-teste-123")))
        db.commit()
    r = cliente.post("/api/auth/entrar", json={"email": "admin@teste.com", "senha": "senha-de-teste-123"})
    assert r.status_code == 200, r.text
    return {"Authorization": f"Bearer {r.json()['token']}"}


def criar_alvo(db, **extra) -> Alvo:
    dados = dict(nome="Banco de teste", host="127.0.0.1", porta=5432, banco="loja", usuario="leitor",
                 senha_cifrada=cifrar("segredo"), intervalo_minutos=60, retencao_qtd=3)
    dados.update(extra)
    alvo = Alvo(**dados)
    db.add(alvo)
    db.commit()
    return alvo


class CanalFalso:
    nome = "falso"

    def __init__(self, falhar: bool = False):
        self.mensagens: list[str] = []
        self.falhar = falhar

    def enviar(self, texto: str) -> None:
        if self.falhar:
            raise RuntimeError("canal fora do ar")
        self.mensagens.append(texto)


class AdaptadorFalso:
    """Um 'PostgreSQL de mentira' para testar o fluxo sem servidor de verdade."""

    def __init__(self, antes=None, depois=None, restaurado=None, falha_dump=None, falha_restaurar=None,
                 falha_validar=None, falha_apagar=False, conteudo=b"conteudo-do-backup"):
        self.antes = antes if antes is not None else {"public.clientes": 10, "public.pedidos": 25}
        self.depois = depois if depois is not None else dict(self.antes)
        self.restaurado = restaurado if restaurado is not None else dict(self.depois)
        self.falha_dump, self.falha_restaurar = falha_dump, falha_restaurar
        self.falha_validar, self.falha_apagar = falha_validar, falha_apagar
        self.conteudo = conteudo
        self._chamadas_principal = 0
        self.temporarios_criados: list[str] = []
        self.temporarios_apagados: list[str] = []

    def testar(self):
        return "16.0"

    def contar_linhas(self, banco=None):
        if banco is not None:
            return dict(self.restaurado)
        self._chamadas_principal += 1
        return dict(self.antes if self._chamadas_principal == 1 else self.depois)

    def dump(self, destino: Path):
        if self.falha_dump:
            destino.write_bytes(b"pela-metade")   # deixa lixo de propósito: o sistema precisa limpar
            raise self.falha_dump
        destino.write_bytes(self.conteudo)

    def validar_arquivo(self, arquivo):
        if self.falha_validar:
            raise self.falha_validar

    def criar_banco_temporario(self):
        nome = f"guardiao_tmp_{len(self.temporarios_criados):012x}"
        self.temporarios_criados.append(nome)
        return nome

    def restaurar(self, arquivo, banco_temporario):
        if self.falha_restaurar:
            raise self.falha_restaurar
        return []

    def apagar_banco_temporario(self, banco_temporario):
        if self.falha_apagar:
            raise RuntimeError("não consegui apagar")
        self.temporarios_apagados.append(banco_temporario)


@pytest.fixture
def usar_adaptador(monkeypatch):
    def _usar(adaptador):
        monkeypatch.setattr(backup, "fabrica_adaptador", lambda alvo: adaptador)
        return adaptador
    return _usar


def rodar_backup(db, alvo, origem="MANUAL") -> Execucao:
    """Cria e processa uma execução de forma síncrona (sem thread)."""
    execucao = backup.iniciar_execucao(db, alvo, origem)
    backup.processar_execucao(execucao.id)
    db.expire_all()
    return db.get(Execucao, execucao.id)
