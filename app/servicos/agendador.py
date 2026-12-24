"""Agendador: uma thread que, a cada poucos segundos, vê quais bancos estão com backup vencido."""
import logging
import threading

from sqlalchemy import select

from ..db import SessaoLocal
from ..models import Alvo, agora
from . import alertas, backup, saude

log = logging.getLogger("guardiao.agendador")


class Agendador(threading.Thread):
    def __init__(self, intervalo_s: float = 20.0):
        super().__init__(name="guardiao-agendador", daemon=True)
        self.intervalo_s = intervalo_s
        self._parar = threading.Event()

    def parar(self) -> None:
        self._parar.set()

    def run(self) -> None:
        log.info("Agendador ligado (verifica a cada %.0f s).", self.intervalo_s)
        while not self._parar.wait(self.intervalo_s):
            try:
                self.uma_rodada()
            except Exception:
                log.exception("Erro na rodada do agendador")  # a thread continua viva

    def uma_rodada(self) -> list[int]:
        """Inicia os backups vencidos. Devolve os ids das execuções criadas (útil nos testes)."""
        criadas = []
        with SessaoLocal() as db:
            momento = agora()
            for alvo in db.scalars(select(Alvo).where(Alvo.ativo.is_(True))):
                if saude.esta_devido(alvo, saude.ultima_execucao(db, alvo.id), momento):
                    try:
                        execucao = backup.iniciar_execucao(db, alvo, "AGENDADA")
                    except Exception:
                        continue  # já tem uma rodando
                    criadas.append(execucao.id)
                    backup.disparar_em_segundo_plano(execucao.id)
            alertas.avaliar_atrasos(db)
        return criadas
