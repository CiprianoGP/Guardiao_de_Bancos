"""Configuração do Guardião de Bancos.

Tudo vem de variáveis de ambiente. Para não precisar digitá-las toda vez, o programa
também lê um arquivo `.env` na raiz do projeto (ele fica no .gitignore: NUNCA o publique).
"""
import os
import secrets
from pathlib import Path

RAIZ = Path(__file__).resolve().parent.parent


def _carregar_env(caminho: Path) -> None:
    """Lê linhas CHAVE=VALOR do .env sem sobrescrever o que já existe no ambiente."""
    if os.environ.get("GUARDIAO_SEM_ENV") or not caminho.is_file():
        return
    for linha in caminho.read_text(encoding="utf-8").splitlines():
        linha = linha.strip()
        if not linha or linha.startswith("#") or "=" not in linha:
            continue
        chave, _, valor = linha.partition("=")
        os.environ.setdefault(chave.strip(), valor.strip().strip('"').strip("'"))


_carregar_env(RAIZ / ".env")


def _int(nome: str, padrao: int) -> int:
    try:
        return int(os.environ.get(nome, padrao))
    except ValueError:
        return padrao


# --- Onde ficam os dados (banco de histórico, backups, chaves) ---------------------------
DADOS = Path(os.environ.get("GUARDIAO_DADOS", RAIZ / "dados")).resolve()
BACKUPS = DADOS / "backups"
DADOS.mkdir(parents=True, exist_ok=True)
BACKUPS.mkdir(parents=True, exist_ok=True)
URL_BANCO = f"sqlite:///{(DADOS / 'guardiao.db').as_posix()}"


def _ler_ou_criar_arquivo_secreto(nome: str, gerar) -> str:
    """Segredos que o usuário não definiu no ambiente são gerados uma vez e guardados em dados/."""
    caminho = DADOS / nome
    if caminho.is_file():
        valor = caminho.read_text(encoding="utf-8").strip()
        if valor:
            return valor
    valor = gerar()
    caminho.write_text(valor, encoding="utf-8")
    try:
        caminho.chmod(0o600)  # só o dono lê (no Windows é ignorado)
    except OSError:
        pass
    return valor


def segredo_jwt() -> str:
    valor = os.environ.get("GUARDIAO_SEGREDO")
    if valor:
        if len(valor) < 32:
            raise RuntimeError("GUARDIAO_SEGREDO precisa ter pelo menos 32 caracteres.")
        return valor
    return _ler_ou_criar_arquivo_secreto(".segredo", lambda: secrets.token_urlsafe(48))


def chave_cifra() -> bytes:
    """Chave Fernet que protege as senhas dos bancos cadastrados. Perdeu a chave = perdeu as senhas."""
    from cryptography.fernet import Fernet

    valor = os.environ.get("GUARDIAO_CHAVE")
    if not valor:
        valor = _ler_ou_criar_arquivo_secreto(".chave", lambda: Fernet.generate_key().decode())
    return valor.encode()


# --- Regras de funcionamento --------------------------------------------------------------
TOKEN_MINUTOS = _int("GUARDIAO_TOKEN_MINUTOS", 480)
PBKDF2_ITERACOES = _int("GUARDIAO_PBKDF2", 600_000)
AGENDADOR_ATIVO = os.environ.get("GUARDIAO_AGENDADOR", "1") != "0"
TIMEOUT_BACKUP_S = _int("GUARDIAO_TIMEOUT_BACKUP", 3600)
TIMEOUT_CURTO_S = _int("GUARDIAO_TIMEOUT_CURTO", 60)
REPETIR_APOS_FALHA_MIN = _int("GUARDIAO_REPETIR_APOS_FALHA", 15)
ALERTA_INTERVALO_HORAS = _int("GUARDIAO_ALERTA_INTERVALO_HORAS", 6)
PASTA_FERRAMENTAS_PG = os.environ.get("GUARDIAO_PG_BIN", "")  # ex.: C:\Program Files\PostgreSQL\18\bin

# --- Canais de alerta (todos opcionais) -----------------------------------------------------
TELEGRAM_TOKEN = os.environ.get("GUARDIAO_TELEGRAM_TOKEN", "")
TELEGRAM_CHAT = os.environ.get("GUARDIAO_TELEGRAM_CHAT", "")
SMTP_HOST = os.environ.get("GUARDIAO_SMTP_HOST", "")
SMTP_PORTA = _int("GUARDIAO_SMTP_PORTA", 587)
SMTP_USUARIO = os.environ.get("GUARDIAO_SMTP_USUARIO", "")
SMTP_SENHA = os.environ.get("GUARDIAO_SMTP_SENHA", "")
EMAIL_DE = os.environ.get("GUARDIAO_EMAIL_DE", "")
EMAIL_PARA = os.environ.get("GUARDIAO_EMAIL_PARA", "")
