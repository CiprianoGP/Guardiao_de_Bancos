"""Adaptador do PostgreSQL: usa as ferramentas oficiais pg_dump, pg_restore e psql."""
import csv
import glob
import io
import os
import re
import secrets
import shutil
import subprocess
from pathlib import Path

from .. import config
from .base import Conexao, ErroAdaptador
from .validacao import (PREFIXO_TEMPORARIO, nome_temporario_valido, validar_host,
                        validar_identificador, validar_porta)

_SEM_JANELA = getattr(subprocess, "CREATE_NO_WINDOW", 0)  # Windows: não abrir janelas pretas


# --- achar as ferramentas ----------------------------------------------------------------------
def localizar_ferramenta(nome: str) -> str | None:
    """Procura pg_dump/psql/pg_restore: pasta configurada, PATH, e as pastas padrão do Windows."""
    candidatos = []
    if config.PASTA_FERRAMENTAS_PG:
        candidatos.append(Path(config.PASTA_FERRAMENTAS_PG))
    achado = shutil.which(nome)
    if achado:
        return achado
    for base in sorted(glob.glob(r"C:\Program Files\PostgreSQL\*\bin"), reverse=True):  # versão mais nova primeiro
        candidatos.append(Path(base))
    for pasta in candidatos:
        for sufixo in ("", ".exe"):
            caminho = pasta / f"{nome}{sufixo}"
            if caminho.is_file():
                return str(caminho)
    return None


def versao_da_ferramenta(nome: str) -> str | None:
    exe = localizar_ferramenta(nome)
    if not exe:
        return None
    try:
        r = subprocess.run([exe, "--version"], capture_output=True, text=True, timeout=15, creationflags=_SEM_JANELA)
        return r.stdout.strip() or None
    except (OSError, subprocess.SubprocessError):
        return None


# --- mensagens de erro compreensíveis ------------------------------------------------------------
_DICAS = [
    (r"password authentication failed|autentica..o do tipo senha falhou|autentica..o .* falhou",
     "usuário ou senha incorretos"),
    (r"could not connect|connection refused|connection timed out|timeout expired|n.o foi poss.vel conectar|conex.o recusada|recusou",
     "não consegui conectar no servidor (confira servidor, porta e se o PostgreSQL está ligado)"),
    (r"database .* does not exist|banco de dados .* n.o existe",
     "esse banco de dados não existe nesse servidor"),
    (r"role .* does not exist|role .* n.o existe",
     "esse usuário não existe nesse servidor"),
    (r"permission denied|permiss.o negada|must be owner|precisa ser o dono",
     "o usuário não tem permissão para isso"),
    (r"server version mismatch|vers.o do servidor",
     "a versão do pg_dump é MAIS ANTIGA que a do servidor; instale ferramentas da mesma versão ou mais nova"),
    (r"permission denied to create database|permiss.o negada para criar banco",
     "o usuário de restauração precisa da permissão CREATEDB"),
]


def _resumir(stderr: str, limite: int = 500) -> str:
    linhas = [l.strip() for l in (stderr or "").splitlines() if l.strip()]
    texto = " | ".join(linhas[:4])
    dica = next((d for padrao, d in _DICAS if re.search(padrao, stderr or "", re.I)), None)
    texto = (texto[:limite] + "…") if len(texto) > limite else texto
    return f"{dica.capitalize()}. Detalhe técnico: {texto}" if dica else (texto or "erro sem mensagem")


def _quotar(identificador: str) -> str:
    """Coloca aspas duplas em um identificador SQL ('tabela' -> '"tabela"')."""
    return '"' + identificador.replace('"', '""') + '"'


def _literal(texto: str) -> str:
    return "'" + texto.replace("'", "''") + "'"


def _decodificar(dados: bytes) -> str:
    """UTF-8 e, se não der, Windows-1252 (linha a linha).

    No Windows em português, o servidor manda o erro de autenticação em Windows-1252,
    antes de a codificação do cliente (UTF8) entrar em vigor.
    """
    linhas = []
    for linha in dados.replace(b"\r\n", b"\n").split(b"\n"):
        try:
            linhas.append(linha.decode("utf-8"))
        except UnicodeDecodeError:
            linhas.append(linha.decode("cp1252", errors="replace"))
    return "\n".join(linhas)


class AdaptadorPostgres:
    tipo = "postgresql"

    def __init__(self, principal: Conexao, restauracao: Conexao):
        """`principal`: lê o banco e gera o backup. `restauracao`: cria/apaga o banco temporário."""
        for c in (principal, restauracao):
            validar_host(c.host)
            validar_porta(c.porta)
            validar_identificador(c.usuario, "Usuário")
            validar_identificador(c.banco, "Banco")
        self.principal = principal
        self.restauracao = restauracao

    # --- execução de programas ---------------------------------------------------------------
    def _exe(self, nome: str) -> str:
        exe = localizar_ferramenta(nome)
        if not exe:
            raise ErroAdaptador(
                f"Não encontrei o programa '{nome}'. Instale o PostgreSQL (ferramentas de linha de comando) "
                "e coloque a pasta bin no PATH, ou defina GUARDIAO_PG_BIN."
            )
        return exe

    def _rodar(self, args: list[str], conexao: Conexao, entrada: str | None = None,
               timeout: int | None = None) -> subprocess.CompletedProcess:
        # A senha vai por variável de ambiente (PGPASSWORD), nunca na linha de comando,
        # onde qualquer um que liste os processos poderia vê-la.
        ambiente = {**os.environ, "PGPASSWORD": conexao.senha, "PGCONNECT_TIMEOUT": "10",
                    "PGCLIENTENCODING": "UTF8"}
        try:
            r = subprocess.run(
                args, input=None if entrada is None else entrada.encode("utf-8"), env=ambiente,
                capture_output=True, timeout=timeout or config.TIMEOUT_CURTO_S, creationflags=_SEM_JANELA,
            )
            return subprocess.CompletedProcess(args, r.returncode, _decodificar(r.stdout), _decodificar(r.stderr))
        except subprocess.TimeoutExpired as exc:
            raise ErroAdaptador(f"Tempo esgotado ({exc.timeout:.0f} s) em {Path(args[0]).stem}.") from exc
        except OSError as exc:
            raise ErroAdaptador(f"Não consegui executar {Path(args[0]).stem}: {exc}") from exc

    def _psql(self, conexao: Conexao, sql: str, timeout: int | None = None, csv_saida: bool = False) -> str:
        args = [self._exe("psql"), "-X", "-q", "-w", "-v", "ON_ERROR_STOP=1",
                "-h", conexao.host, "-p", str(conexao.porta), "-U", conexao.usuario, "-d", conexao.banco]
        if csv_saida:
            args += ["--csv", "-t"]
        else:
            args += ["-A", "-t"]
        r = self._rodar(args, conexao, entrada=sql, timeout=timeout)
        if r.returncode != 0:
            raise ErroAdaptador(_resumir(r.stderr))
        return r.stdout

    # --- teste de conexão -----------------------------------------------------------------------
    def testar(self) -> str:
        versao = self._psql(self.principal, "SHOW server_version;").strip()
        self._exe("pg_dump")
        self._exe("pg_restore")
        # o usuário de restauração precisa poder criar bancos
        pode = self._psql(self.restauracao,
                          "SELECT rolcreatedb OR rolsuper FROM pg_roles WHERE rolname = current_user;").strip()
        if pode != "t":
            raise ErroAdaptador(
                f"O usuário de restauração '{self.restauracao.usuario}' não tem a permissão CREATEDB, "
                "necessária para o teste de restauração em banco temporário."
            )
        return versao

    # --- contagem de linhas ---------------------------------------------------------------------
    def contar_linhas(self, banco: str | None = None) -> dict[str, int]:
        conexao = self.principal if banco is None else Conexao(
            self.restauracao.host, self.restauracao.porta, banco,
            self.restauracao.usuario, self.restauracao.senha)
        listagem = self._psql(conexao, """
            SELECT n.nspname, c.relname
              FROM pg_class c JOIN pg_namespace n ON n.oid = c.relnamespace
             WHERE c.relkind IN ('r', 'p')
               AND n.nspname NOT IN ('pg_catalog', 'information_schema')
               AND n.nspname NOT LIKE 'pg\\_toast%' AND n.nspname NOT LIKE 'pg\\_temp%'
             ORDER BY 1, 2;""", csv_saida=True)
        tabelas = [(l[0], l[1]) for l in csv.reader(io.StringIO(listagem)) if len(l) == 2]
        if not tabelas:
            return {}
        sql = "\n".join(
            f"SELECT {_literal(f'{esquema}.{tabela}')}, count(*) FROM {_quotar(esquema)}.{_quotar(tabela)};"
            for esquema, tabela in tabelas)
        saida = self._psql(conexao, sql, timeout=config.TIMEOUT_BACKUP_S, csv_saida=True)
        return {l[0]: int(l[1]) for l in csv.reader(io.StringIO(saida)) if len(l) == 2}

    # --- backup -------------------------------------------------------------------------------------
    def dump(self, destino: Path) -> None:
        c = self.principal
        args = [self._exe("pg_dump"), "-w", "--format=custom", "--lock-wait-timeout=30000",
                "-h", c.host, "-p", str(c.porta), "-U", c.usuario, "-f", str(destino), c.banco]
        r = self._rodar(args, c, timeout=config.TIMEOUT_BACKUP_S)
        if r.returncode != 0:
            raise ErroAdaptador(_resumir(r.stderr))
        if not destino.is_file() or destino.stat().st_size == 0:
            raise ErroAdaptador("O pg_dump terminou sem erro, mas não gerou o arquivo.")

    def validar_arquivo(self, arquivo: Path) -> None:
        r = self._rodar([self._exe("pg_restore"), "--list", str(arquivo)], self.restauracao)
        if r.returncode != 0:
            raise ErroAdaptador("O arquivo de backup está corrompido ou ilegível. " + _resumir(r.stderr))

    # --- restauração em banco temporário -------------------------------------------------------------------
    def _conexao_temporaria(self, nome: str) -> Conexao:
        r = self.restauracao
        return Conexao(r.host, r.porta, nome, r.usuario, r.senha)

    def criar_banco_temporario(self) -> str:
        nome = PREFIXO_TEMPORARIO + secrets.token_hex(6)
        manutencao = Conexao(self.restauracao.host, self.restauracao.porta, "postgres",
                             self.restauracao.usuario, self.restauracao.senha)
        self._psql(manutencao, f"CREATE DATABASE {_quotar(nome)};")
        return nome

    def restaurar(self, arquivo: Path, banco_temporario: str) -> list[str]:
        if not nome_temporario_valido(banco_temporario):
            raise ErroAdaptador("Nome de banco temporário inesperado; restauração recusada por segurança.")
        c = self.restauracao
        # --no-owner/--no-privileges: o banco temporário é do usuário de restauração; donos e
        # permissões do banco original não existem aqui e não importam para provar que os dados voltam.
        args = [self._exe("pg_restore"), "-w", "--no-owner", "--no-privileges",
                "-h", c.host, "-p", str(c.porta), "-U", c.usuario, "-d", banco_temporario, str(arquivo)]
        r = self._rodar(args, c, timeout=config.TIMEOUT_BACKUP_S)
        if r.returncode == 0:
            return []
        # Código 1 também aparece para falhas graves, então olhamos a mensagem final: "errors ignored"
        # significa que ele continuou e restaurou o resto; a verificação das linhas decide o resultado.
        if re.search(r"errors ignored on restore|erros ignorados", r.stderr or "", re.I):
            erros = [l.strip() for l in r.stderr.splitlines() if re.search(r"error:|erro:", l, re.I)]
            return erros[:10] or ["pg_restore ignorou alguns erros"]
        raise ErroAdaptador(_resumir(r.stderr))

    def apagar_banco_temporario(self, banco_temporario: str) -> None:
        if not nome_temporario_valido(banco_temporario):
            return  # nunca apagamos algo que não criamos
        manutencao = Conexao(self.restauracao.host, self.restauracao.porta, "postgres",
                             self.restauracao.usuario, self.restauracao.senha)
        self._psql(manutencao, f"DROP DATABASE IF EXISTS {_quotar(banco_temporario)} WITH (FORCE);")
