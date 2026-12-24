"""O fluxo principal: backup -> prova de restauração -> retenção -> alertas."""
import hashlib
import json
import logging
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from sqlalchemy import select, update
from sqlalchemy.orm import Session

from .. import adaptadores
from ..adaptadores.base import ErroAdaptador
from ..db import SessaoLocal
from ..errors import ErroNegocio
from ..models import (EM_ANDAMENTO, FALHA_BACKUP, FALHA_RESTAURACAO, SUCESSO, Alvo, Execucao, agora)
from . import alertas, retencao, verificacao

log = logging.getLogger("guardiao.backup")

# Troque nos testes para usar um adaptador de mentira.
fabrica_adaptador = adaptadores.adaptador_do_alvo

_trava_de_inicio = threading.Lock()   # evita duas execuções simultâneas do mesmo banco
_executor = ThreadPoolExecutor(max_workers=2, thread_name_prefix="guardiao-backup")


def sha256_do_arquivo(caminho: Path) -> str:
    h = hashlib.sha256()
    with caminho.open("rb") as f:
        for bloco in iter(lambda: f.read(1024 * 1024), b""):  # em blocos: funciona com arquivos de GBs
            h.update(bloco)
    return h.hexdigest()


def iniciar_execucao(db: Session, alvo: Alvo, origem: str) -> Execucao:
    """Cria o registro 'em andamento'. Recusa se já houver outra rodando para o mesmo banco."""
    with _trava_de_inicio:
        rodando = db.scalars(select(Execucao).where(
            Execucao.alvo_id == alvo.id, Execucao.status == EM_ANDAMENTO).limit(1)).first()
        if rodando:
            raise ErroNegocio(409, "Já existe um backup em andamento para este banco.")
        execucao = Execucao(alvo_id=alvo.id, origem=origem, etapa="na fila")
        db.add(execucao)
        db.commit()
        return execucao


def disparar_em_segundo_plano(execucao_id: int) -> None:
    _executor.submit(processar_execucao, execucao_id)


def marcar_interrompidas(db: Session) -> int:
    """Se o servidor foi desligado no meio de um backup, o registro ficaria 'em andamento' para sempre."""
    resultado = db.execute(update(Execucao).where(Execucao.status == EM_ANDAMENTO).values(
        status=FALHA_BACKUP, finalizado_em=agora(), etapa="interrompida",
        erro="Interrompido: o Guardião foi desligado durante o backup."))
    db.commit()
    return resultado.rowcount or 0


def _etapa(db: Session, execucao: Execucao, texto: str) -> None:
    execucao.etapa = texto
    db.commit()


def processar_execucao(execucao_id: int) -> None:
    with SessaoLocal() as db:
        execucao = db.get(Execucao, execucao_id)
        alvo = db.get(Alvo, execucao.alvo_id)
        arquivo_parcial: Path | None = None
        banco_temporario: str | None = None
        adaptador = None
        try:
            adaptador = fabrica_adaptador(alvo)

            # 1) fotografia do tamanho do banco ANTES do dump
            _etapa(db, execucao, "contando linhas (antes)")
            antes = adaptador.contar_linhas()

            # 2) o backup em si
            _etapa(db, execucao, "gerando o backup")
            pasta = retencao.pasta_do_alvo(alvo.id)
            pasta.mkdir(parents=True, exist_ok=True)
            nome = execucao.iniciado_em.strftime("%Y%m%d-%H%M%S") + f"-{execucao.id}.dump"
            arquivo_parcial = pasta / (nome + ".parcial")   # só vira definitivo se tudo der certo
            inicio = time.monotonic()
            adaptador.dump(arquivo_parcial)
            arquivo = pasta / nome
            arquivo_parcial.replace(arquivo)
            arquivo_parcial = None
            execucao.duracao_backup_s = round(time.monotonic() - inicio, 2)

            # 3) impressão digital: se o arquivo mudar um bit, o SHA-256 muda
            _etapa(db, execucao, "calculando SHA-256")
            execucao.arquivo = nome
            execucao.tamanho_bytes = arquivo.stat().st_size
            execucao.sha256 = sha256_do_arquivo(arquivo)
            db.commit()

            _etapa(db, execucao, "contando linhas (depois)")
            depois = adaptador.contar_linhas()
        except Exception as exc:
            _falhar(db, execucao, FALHA_BACKUP, exc, arquivo_parcial)
            return _depois(db, alvo, execucao)

        # 4) a PROVA: restaurar de verdade num banco descartável
        inicio = time.monotonic()
        try:
            _etapa(db, execucao, "validando o arquivo")
            adaptador.validar_arquivo(arquivo)
            _etapa(db, execucao, "restaurando em banco temporário")
            banco_temporario = adaptador.criar_banco_temporario()
            avisos_restauracao = adaptador.restaurar(arquivo, banco_temporario)
            _etapa(db, execucao, "conferindo as linhas")
            restaurado = adaptador.contar_linhas(banco_temporario)
            resultado = verificacao.comparar_contagens(antes, depois, restaurado, alvo.tolerancia_linhas_pct)
            resultado.avisos = [f"pg_restore: {a}" for a in avisos_restauracao] + resultado.avisos
            execucao.verificacao_json = json.dumps(resultado.como_dict(), ensure_ascii=False)
            execucao.duracao_restauracao_s = round(time.monotonic() - inicio, 2)
            if resultado.ok:
                execucao.status = SUCESSO
                execucao.erro = None
            else:
                execucao.status = FALHA_RESTAURACAO
                execucao.erro = verificacao.resumir_falha(resultado)
            execucao.etapa = "concluída"
            execucao.finalizado_em = agora()
            db.commit()
        except Exception as exc:
            execucao.duracao_restauracao_s = round(time.monotonic() - inicio, 2)
            _falhar(db, execucao, FALHA_RESTAURACAO, exc, None)
        finally:
            if banco_temporario:   # sempre limpa o banco descartável, mesmo se deu erro
                try:
                    adaptador.apagar_banco_temporario(banco_temporario)
                except Exception as exc:
                    log.warning("Não consegui apagar o banco temporário %s: %s", banco_temporario, exc)
                    _anotar_aviso(db, execucao, f"Banco temporário '{banco_temporario}' ficou no servidor; apague-o à mão.")
        _depois(db, alvo, execucao)


def _anotar_aviso(db: Session, execucao: Execucao, texto: str) -> None:
    dados = json.loads(execucao.verificacao_json) if execucao.verificacao_json else {"ok": False, "avisos": []}
    dados.setdefault("avisos", []).append(texto)
    execucao.verificacao_json = json.dumps(dados, ensure_ascii=False)
    db.commit()


def _falhar(db: Session, execucao: Execucao, status: str, exc: Exception, parcial: Path | None) -> None:
    if parcial is not None:
        parcial.unlink(missing_ok=True)
    if isinstance(exc, (ErroAdaptador, ValueError)):
        mensagem = str(exc)
    else:
        log.exception("Erro inesperado no backup %s", execucao.id)
        mensagem = f"Erro inesperado ({type(exc).__name__}): {str(exc)[:300]}"
    execucao.status = status
    execucao.erro = mensagem[:2000]
    execucao.etapa = "falhou"
    execucao.finalizado_em = agora()
    db.commit()


def _depois(db: Session, alvo: Alvo, execucao: Execucao) -> None:
    """Retenção e alertas nunca podem estragar o resultado do backup: erro aqui só vai para o log."""
    try:
        retencao.aplicar_retencao(db, alvo)
    except Exception:
        log.exception("Falha ao aplicar a retenção")
    try:
        alertas.avaliar_execucao(db, alvo, execucao)
    except Exception:
        log.exception("Falha ao avaliar alertas")
