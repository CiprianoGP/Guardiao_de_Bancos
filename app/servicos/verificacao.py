"""Compara o banco original com o banco restaurado.

Problema real: o banco original continua recebendo dados enquanto o backup roda. Se contássemos
só depois, uma diferença de poucas linhas pareceria "falha". A solução é contar ANTES e DEPOIS do
dump: a contagem do banco restaurado deve cair entre as duas (o dump é uma "foto" tirada no meio).
"""
import math
from dataclasses import asdict, dataclass, field


@dataclass
class ResultadoVerificacao:
    ok: bool
    tabelas_verificadas: int = 0
    linhas_verificadas: int = 0
    ausentes: list[str] = field(default_factory=list)       # existiam e não voltaram: falha
    divergentes: list[dict] = field(default_factory=list)   # voltaram com número de linhas fora do esperado: falha
    avisos: list[str] = field(default_factory=list)         # tabelas instáveis, erros ignorados etc.: só informação

    def como_dict(self) -> dict:
        return asdict(self)


def comparar_contagens(antes: dict[str, int], depois: dict[str, int], restaurado: dict[str, int],
                       tolerancia_pct: float = 0.0) -> ResultadoVerificacao:
    # Só exigimos tabelas que existiam durante TODO o backup. Uma tabela criada ou apagada no meio
    # do backup é "instável": não dá para saber se deveria estar no arquivo.
    exigidas = sorted(set(antes) & set(depois))
    instaveis = sorted(set(antes) ^ set(depois))
    resultado = ResultadoVerificacao(ok=True)

    for tabela in exigidas:
        if tabela not in restaurado:
            resultado.ausentes.append(tabela)
            continue
        minimo, maximo = sorted((antes[tabela], depois[tabela]))
        folga = math.ceil(maximo * tolerancia_pct / 100.0)
        r = restaurado[tabela]
        if not (minimo - folga <= r <= maximo + folga):
            resultado.divergentes.append(
                {"tabela": tabela, "linhas_origem_min": minimo, "linhas_origem_max": maximo, "linhas_restauradas": r}
            )
        else:
            resultado.linhas_verificadas += r
    resultado.tabelas_verificadas = len(exigidas) - len(resultado.ausentes) - len(resultado.divergentes)

    if instaveis:
        resultado.avisos.append("Tabelas criadas ou apagadas durante o backup (ignoradas): " + ", ".join(instaveis))
    extras = sorted(set(restaurado) - set(antes) - set(depois))
    if extras:
        resultado.avisos.append("Tabelas na restauração que não estavam no original: " + ", ".join(extras))
    if not exigidas:
        resultado.avisos.append("O banco não tem tabelas: não há o que comparar.")

    resultado.ok = not resultado.ausentes and not resultado.divergentes
    return resultado


def resumir_falha(resultado: ResultadoVerificacao) -> str:
    partes = []
    if resultado.ausentes:
        partes.append(f"{len(resultado.ausentes)} tabela(s) não voltaram: " + ", ".join(resultado.ausentes[:5]))
    for d in resultado.divergentes[:3]:
        partes.append(
            f"{d['tabela']}: esperado {d['linhas_origem_min']}–{d['linhas_origem_max']} linhas, "
            f"voltaram {d['linhas_restauradas']}")
    if len(resultado.divergentes) > 3:
        partes.append(f"(+{len(resultado.divergentes) - 3} tabelas com divergência)")
    return "; ".join(partes) or "verificação falhou"
