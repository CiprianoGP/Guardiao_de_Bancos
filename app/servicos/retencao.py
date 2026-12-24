"""Retenção: guarda só os N backups mais recentes de cada banco e apaga o resto do disco."""
import logging
from pathlib import Path

from sqlalchemy import select
from sqlalchemy.orm import Session

from .. import config
from ..models import SUCESSO, Alvo, Execucao

log = logging.getLogger("guardiao.retencao")


def pasta_do_alvo(alvo_id: int) -> Path:
    return config.BACKUPS / str(alvo_id)  # só o número: nunca um nome vindo do usuário


def caminho_do_arquivo(execucao: Execucao) -> Path | None:
    if not execucao.arquivo or execucao.apagado:
        return None
    return pasta_do_alvo(execucao.alvo_id) / Path(execucao.arquivo).name  # .name corta qualquer "../"


def aplicar_retencao(db: Session, alvo: Alvo) -> list[int]:
    """Apaga arquivos além do limite. Devolve os ids das execuções cujos arquivos foram removidos.

    Regra de ouro: NUNCA apaga o backup restaurável mais recente, mesmo que os últimos N
    tenham sido todos falhas. Sem isso, uma sequência de erros poderia destruir o único backup bom.
    """
    com_arquivo = list(db.scalars(
        select(Execucao)
        .where(Execucao.alvo_id == alvo.id, Execucao.arquivo.is_not(None), Execucao.apagado.is_(False))
        .order_by(Execucao.iniciado_em.desc(), Execucao.id.desc())
    ))
    protegido = next((e.id for e in com_arquivo if e.status == SUCESSO), None)
    manter = {e.id for e in com_arquivo[: max(alvo.retencao_qtd, 1)]}
    if protegido is not None:
        manter.add(protegido)

    removidos = []
    for e in com_arquivo:
        if e.id in manter:
            continue
        caminho = caminho_do_arquivo(e)
        try:
            if caminho is not None:
                caminho.unlink(missing_ok=True)
            e.apagado = True
            removidos.append(e.id)
        except OSError as exc:
            log.warning("Não consegui apagar %s: %s", caminho, exc)
    db.commit()
    return removidos
