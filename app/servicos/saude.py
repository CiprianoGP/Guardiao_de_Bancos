"""Calcula a situação de cada banco a partir do histórico (sem guardar estado: sempre recalcula)."""
from datetime import datetime, timedelta

from sqlalchemy import select
from sqlalchemy.orm import Session

from .. import config
from ..models import EM_ANDAMENTO, FALHA_BACKUP, FALHAS, SUCESSO, Alvo, Execucao

# Folga antes de chamar de "atrasado": o backup tem tempo de rodar (e de restaurar) sem falso alarme.
FATOR_ATRASO = 1.5
FOLGA_ATRASO = timedelta(minutes=10)


def iso(momento: datetime | None) -> str | None:
    return None if momento is None else momento.isoformat(timespec="seconds") + "Z"


def _espera(alvo: Alvo, ultima: Execucao) -> timedelta:
    espera = timedelta(minutes=alvo.intervalo_minutos)
    if ultima.status in FALHAS:  # depois de uma falha, tenta de novo mais cedo (sem martelar o servidor)
        espera = min(espera, timedelta(minutes=config.REPETIR_APOS_FALHA_MIN))
    return espera


def esta_devido(alvo: Alvo, ultima: Execucao | None, agora: datetime) -> bool:
    """O agendador deve iniciar um backup agora?"""
    if not alvo.ativo:
        return False
    if ultima is None:
        return True
    if ultima.status == EM_ANDAMENTO:
        return False
    return agora - ultima.iniciado_em >= _espera(alvo, ultima)


def quando_sera_a_proxima(alvo: Alvo, ultima: Execucao | None, agora: datetime) -> datetime | None:
    if not alvo.ativo or (ultima is not None and ultima.status == EM_ANDAMENTO):
        return None
    if ultima is None:
        return agora
    return max(ultima.iniciado_em + _espera(alvo, ultima), agora)


def ultima_execucao(db: Session, alvo_id: int) -> Execucao | None:
    return db.scalars(select(Execucao).where(Execucao.alvo_id == alvo_id)
                      .order_by(Execucao.iniciado_em.desc(), Execucao.id.desc()).limit(1)).first()


def ultimo_sucesso(db: Session, alvo_id: int) -> Execucao | None:
    return db.scalars(select(Execucao).where(Execucao.alvo_id == alvo_id, Execucao.status == SUCESSO)
                      .order_by(Execucao.iniciado_em.desc(), Execucao.id.desc()).limit(1)).first()


def estado_do_alvo(db: Session, alvo: Alvo, agora: datetime) -> dict:
    """Devolve {'estado', 'motivo'}. Estados: pausado, em_andamento, sem_backup, falha, atrasado, ok."""
    ultima = ultima_execucao(db, alvo.id)
    sucesso = ultimo_sucesso(db, alvo.id)

    if not alvo.ativo:
        return {"estado": "pausado", "motivo": "Agendamento pausado."}
    if ultima is None:
        return {"estado": "sem_backup", "motivo": "Ainda não houve nenhum backup."}
    if ultima.status == EM_ANDAMENTO:
        return {"estado": "em_andamento", "motivo": f"Em andamento: {ultima.etapa}."}
    if ultima.status in FALHAS:
        quando = "O backup falhou" if ultima.status == FALHA_BACKUP else "O backup NÃO restaurou"
        return {"estado": "falha", "motivo": f"{quando}: {ultima.erro or 'sem detalhes'}"}
    limite = timedelta(minutes=alvo.intervalo_minutos) * FATOR_ATRASO + FOLGA_ATRASO
    if sucesso is not None and agora - (sucesso.finalizado_em or sucesso.iniciado_em) > limite:
        return {"estado": "atrasado", "motivo": "O último backup restaurável está mais velho do que deveria."}
    return {"estado": "ok", "motivo": "Último backup restaurado com sucesso."}


def variacao_de_tamanho_pct(db: Session, alvo_id: int) -> float | None:
    """Variação (%) do tamanho do último backup bom em relação ao anterior; None se não dá para comparar."""
    ultimos = list(db.scalars(select(Execucao).where(Execucao.alvo_id == alvo_id, Execucao.status == SUCESSO,
                                                     Execucao.tamanho_bytes.is_not(None))
                              .order_by(Execucao.iniciado_em.desc(), Execucao.id.desc()).limit(2)))
    if len(ultimos) < 2 or not ultimos[1].tamanho_bytes:
        return None
    return (ultimos[0].tamanho_bytes - ultimos[1].tamanho_bytes) * 100.0 / ultimos[1].tamanho_bytes
