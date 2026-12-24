import shutil

from fastapi import APIRouter, Depends, Query
from sqlalchemy import select
from sqlalchemy.orm import Session

from .. import config
from ..adaptadores.postgres import localizar_ferramenta, versao_da_ferramenta
from ..db import get_db
from ..models import Alerta, Alvo
from ..security import usuario_atual
from ..servicos import alertas, saude

router = APIRouter(dependencies=[Depends(usuario_atual)], tags=["Sistema e alertas"])

VERSAO = "1.0.0"


@router.get("/sistema")
def diagnostico():
    """Tudo que ajuda a descobrir por que algo não funciona: ferramentas, canais, disco."""
    ferramentas = {}
    for nome in ("pg_dump", "pg_restore", "psql"):
        ferramentas[nome] = {"caminho": localizar_ferramenta(nome), "versao": versao_da_ferramenta(nome)}
    uso = shutil.disk_usage(config.BACKUPS)
    return {
        "versao": VERSAO,
        "ferramentas": ferramentas,
        "canais_de_alerta": [c.nome for c in alertas.canais_configurados()],
        "agendador_ativo": config.AGENDADOR_ATIVO,
        "pasta_de_backups": str(config.BACKUPS),
        "disco_livre_bytes": uso.free,
        "disco_total_bytes": uso.total,
    }


@router.get("/alertas")
def listar_alertas(limite: int = Query(default=50, ge=1, le=200), db: Session = Depends(get_db)):
    nomes = {a.id: a.nome for a in db.scalars(select(Alvo))}
    linhas = db.scalars(select(Alerta).order_by(Alerta.id.desc()).limit(limite))
    return [{"id": a.id, "tipo": a.tipo, "banco": nomes.get(a.alvo_id), "mensagem": a.mensagem,
             "criado_em": saude.iso(a.criado_em), "enviado": a.enviado, "resultado": a.resultado}
            for a in linhas]


@router.post("/alertas/teste")
def enviar_teste(db: Session = Depends(get_db)):
    alerta = alertas.disparar(db, alertas.TESTE, None,
                              "[TESTE] Guardião de Bancos\nSe você recebeu esta mensagem, os alertas estão funcionando.",
                              ignorar_intervalo=True)
    return {"enviado": alerta.enviado, "resultado": alerta.resultado}
