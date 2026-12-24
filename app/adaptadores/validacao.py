"""Validação dos dados que viram argumentos de programas externos (pg_dump, psql...).

Os comandos são sempre executados SEM shell (lista de argumentos), então não existe "injeção de
comando" clássica. Mesmo assim validamos: um nome começando com '-' viraria uma OPÇÃO do programa
("injeção de argumento"), e nomes estranhos só dão dor de cabeça.
"""
import re

_HOST = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._:-]{0,252}$")          # nome, IPv4 ou IPv6 simples
_IDENT = re.compile(r"^[A-Za-z0-9_][A-Za-z0-9_$.@-]{0,62}$")        # banco e usuário
PREFIXO_TEMPORARIO = "guardiao_tmp_"
_TEMPORARIO = re.compile(rf"^{PREFIXO_TEMPORARIO}[0-9a-f]{{12}}$")


def validar_host(valor: str) -> str:
    if not _HOST.match(valor or ""):
        raise ValueError("Servidor inválido: use só letras, números, ponto, dois-pontos e hífen.")
    return valor


def validar_identificador(valor: str, rotulo: str = "Nome") -> str:
    if not _IDENT.match(valor or ""):
        raise ValueError(
            f"{rotulo} inválido: use letras, números, _ $ . @ - (até 63 caracteres, sem começar com hífen)."
        )
    return valor


def validar_porta(valor: int) -> int:
    if not 1 <= int(valor) <= 65535:
        raise ValueError("Porta inválida (use de 1 a 65535).")
    return int(valor)


def nome_temporario_valido(valor: str) -> bool:
    """Só apagamos bancos que NÓS criamos (nome com o prefixo e sufixo aleatório esperado)."""
    return bool(_TEMPORARIO.match(valor or ""))
