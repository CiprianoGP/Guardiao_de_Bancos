import json
import shutil

from fastapi import APIRouter, Depends, Query
from sqlalchemy import select
from sqlalchemy.orm import Session

from .. import adaptadores
from ..adaptadores.base import Conexao, ErroAdaptador
from ..adaptadores.postgres import AdaptadorPostgres
from ..crypto import cifrar, decifrar
from ..db import get_db
from ..errors import ErroNegocio
from ..models import SUCESSO, Alvo, Execucao, agora
from ..schemas import AlvoIn, AtivoIn
from ..security import usuario_atual
from ..servicos import backup, retencao, saude

router = APIRouter(dependencies=[Depends(usuario_atual)], tags=["Bancos protegidos"])


def _alvo_ou_404(db: Session, alvo_id: int) -> Alvo:
    alvo = db.get(Alvo, alvo_id)
    if alvo is None:
        raise ErroNegocio(404, "Banco não encontrado.")
    return alvo


def _execucao_resumo(e: Execucao) -> dict:
    return {
        "id": e.id, "origem": e.origem, "status": e.status, "etapa": e.etapa,
        "iniciado_em": saude.iso(e.iniciado_em), "finalizado_em": saude.iso(e.finalizado_em),
        "tamanho_bytes": e.tamanho_bytes, "duracao_backup_s": e.duracao_backup_s,
        "duracao_restauracao_s": e.duracao_restauracao_s, "erro": e.erro,
        "arquivo_existe": bool(e.arquivo) and not e.apagado,
    }


def _resumo(db: Session, alvo: Alvo) -> dict:
    momento = agora()
    ultima = saude.ultima_execucao(db, alvo.id)
    sucesso = saude.ultimo_sucesso(db, alvo.id)
    estado = saude.estado_do_alvo(db, alvo, momento)
    recentes = list(db.scalars(select(Execucao).where(Execucao.alvo_id == alvo.id)
                               .order_by(Execucao.id.desc()).limit(14)))
    em_disco = [e for e in db.scalars(select(Execucao).where(
        Execucao.alvo_id == alvo.id, Execucao.arquivo.is_not(None), Execucao.apagado.is_(False)))]
    return {
        "id": alvo.id, "nome": alvo.nome, "tipo": alvo.tipo, "host": alvo.host, "porta": alvo.porta,
        "banco": alvo.banco, "usuario": alvo.usuario, "usuario_restore": alvo.usuario_restore,
        "tem_senha_restore": bool(alvo.senha_restore_cifrada),
        "intervalo_minutos": alvo.intervalo_minutos, "retencao_qtd": alvo.retencao_qtd,
        "tolerancia_linhas_pct": alvo.tolerancia_linhas_pct, "variacao_tamanho_pct": alvo.variacao_tamanho_pct,
        "ativo": alvo.ativo, **estado,
        "ultimo_restauravel_em": saude.iso(sucesso.finalizado_em) if sucesso else None,
        "ultimo_tamanho_bytes": sucesso.tamanho_bytes if sucesso else None,
        "ultima_execucao": _execucao_resumo(ultima) if ultima else None,
        "proxima_execucao_em": saude.iso(saude.quando_sera_a_proxima(alvo, ultima, momento)),
        "historico": [{"id": e.id, "status": e.status, "iniciado_em": saude.iso(e.iniciado_em)}
                      for e in reversed(recentes)],
        "backups_em_disco": len(em_disco),
        "espaco_em_disco_bytes": sum(e.tamanho_bytes or 0 for e in em_disco),
    }


def _aplicar(alvo: Alvo, dados: AlvoIn) -> None:
    alvo.nome, alvo.tipo, alvo.host, alvo.porta = dados.nome, dados.tipo, dados.host, dados.porta
    alvo.banco, alvo.usuario = dados.banco, dados.usuario
    alvo.intervalo_minutos, alvo.retencao_qtd = dados.intervalo_minutos, dados.retencao_qtd
    alvo.tolerancia_linhas_pct, alvo.variacao_tamanho_pct = dados.tolerancia_linhas_pct, dados.variacao_tamanho_pct
    alvo.ativo = dados.ativo
    if dados.senha:
        alvo.senha_cifrada = cifrar(dados.senha)
    alvo.usuario_restore = dados.usuario_restore
    if dados.usuario_restore is None:
        alvo.senha_restore_cifrada = None
    elif dados.senha_restore:
        alvo.senha_restore_cifrada = cifrar(dados.senha_restore)


def _checar_nome_livre(db: Session, nome: str, ignorar_id: int | None = None) -> None:
    existente = db.scalars(select(Alvo).where(Alvo.nome == nome)).first()
    if existente and existente.id != ignorar_id:
        raise ErroNegocio(409, "Já existe um banco com esse nome.")


@router.get("/alvos")
def listar(db: Session = Depends(get_db)):
    return [_resumo(db, a) for a in db.scalars(select(Alvo).order_by(Alvo.nome))]


@router.post("/alvos", status_code=201)
def criar(dados: AlvoIn, db: Session = Depends(get_db)):
    if not dados.senha:
        raise ErroNegocio(422, "Informe a senha do banco.")
    _checar_nome_livre(db, dados.nome)
    alvo = Alvo(senha_cifrada="")
    _aplicar(alvo, dados)
    db.add(alvo)
    db.commit()
    return _resumo(db, alvo)


@router.post("/alvos/testar")
def testar_dados(dados: AlvoIn, alvo_id: int | None = Query(default=None), db: Session = Depends(get_db)):
    """Testa a conexão com os dados do formulário, antes (ou sem) salvar. Ao editar, senha em branco
    usa a senha já guardada."""
    guardado = _alvo_ou_404(db, alvo_id) if alvo_id else None
    try:
        senha = dados.senha or (decifrar(guardado.senha_cifrada) if guardado else "")
        if not senha:
            raise ErroNegocio(422, "Informe a senha do banco para testar.")
        usuario_r = dados.usuario_restore or dados.usuario
        if dados.senha_restore:
            senha_r = dados.senha_restore
        elif dados.usuario_restore and guardado and guardado.senha_restore_cifrada:
            senha_r = decifrar(guardado.senha_restore_cifrada)
        else:
            senha_r = senha
        adaptador = AdaptadorPostgres(
            Conexao(dados.host, dados.porta, dados.banco, dados.usuario, senha),
            Conexao(dados.host, dados.porta, "postgres", usuario_r, senha_r))
        return {"ok": True, "versao": adaptador.testar()}
    except (ErroAdaptador, ValueError) as exc:
        raise ErroNegocio(400, str(exc)) from exc


@router.get("/alvos/{alvo_id}")
def detalhar(alvo_id: int, db: Session = Depends(get_db)):
    return _resumo(db, _alvo_ou_404(db, alvo_id))


@router.put("/alvos/{alvo_id}")
def atualizar(alvo_id: int, dados: AlvoIn, db: Session = Depends(get_db)):
    alvo = _alvo_ou_404(db, alvo_id)
    _checar_nome_livre(db, dados.nome, ignorar_id=alvo.id)
    _aplicar(alvo, dados)
    db.commit()
    return _resumo(db, alvo)


@router.post("/alvos/{alvo_id}/ativo")
def pausar_ou_retomar(alvo_id: int, dados: AtivoIn, db: Session = Depends(get_db)):
    alvo = _alvo_ou_404(db, alvo_id)
    alvo.ativo = dados.ativo
    db.commit()
    return _resumo(db, alvo)


@router.delete("/alvos/{alvo_id}", status_code=204)
def apagar(alvo_id: int, db: Session = Depends(get_db)):
    alvo = _alvo_ou_404(db, alvo_id)
    if saude.ultima_execucao(db, alvo.id) and saude.estado_do_alvo(db, alvo, agora())["estado"] == "em_andamento":
        raise ErroNegocio(409, "Há um backup em andamento. Espere terminar para remover.")
    pasta = retencao.pasta_do_alvo(alvo.id)
    db.delete(alvo)
    db.commit()
    shutil.rmtree(pasta, ignore_errors=True)  # os arquivos de backup deste banco também são apagados


@router.post("/alvos/{alvo_id}/executar", status_code=202)
def executar_agora(alvo_id: int, db: Session = Depends(get_db)):
    alvo = _alvo_ou_404(db, alvo_id)
    execucao = backup.iniciar_execucao(db, alvo, "MANUAL")
    backup.disparar_em_segundo_plano(execucao.id)
    return {"execucao_id": execucao.id}


@router.get("/alvos/{alvo_id}/execucoes")
def historico(alvo_id: int, limite: int = Query(default=30, ge=1, le=200), db: Session = Depends(get_db)):
    _alvo_ou_404(db, alvo_id)
    linhas = db.scalars(select(Execucao).where(Execucao.alvo_id == alvo_id)
                        .order_by(Execucao.id.desc()).limit(limite))
    return [_execucao_resumo(e) for e in linhas]


@router.get("/alvos/{alvo_id}/serie")
def serie_para_grafico(alvo_id: int, db: Session = Depends(get_db)):
    """Tamanho e duração dos últimos backups bons (para o gráfico), do mais antigo ao mais novo."""
    _alvo_ou_404(db, alvo_id)
    linhas = list(db.scalars(select(Execucao).where(Execucao.alvo_id == alvo_id, Execucao.status == SUCESSO)
                             .order_by(Execucao.id.desc()).limit(30)))
    return [{"iniciado_em": saude.iso(e.iniciado_em), "tamanho_bytes": e.tamanho_bytes,
             "duracao_backup_s": e.duracao_backup_s, "duracao_restauracao_s": e.duracao_restauracao_s}
            for e in reversed(linhas)]


@router.get("/execucoes/{execucao_id}")
def detalhar_execucao(execucao_id: int, db: Session = Depends(get_db)):
    e = db.get(Execucao, execucao_id)
    if e is None:
        raise ErroNegocio(404, "Execução não encontrada.")
    return {**_execucao_resumo(e), "alvo_id": e.alvo_id, "sha256": e.sha256, "arquivo": e.arquivo,
            "verificacao": json.loads(e.verificacao_json) if e.verificacao_json else None}
