"""O fluxo completo (backup -> prova de restauração -> retenção -> alertas) com um banco de mentira."""
import json
import threading

import pytest

from app import config
from app.adaptadores.base import ErroAdaptador
from app.errors import ErroNegocio
from app.models import (EM_ANDAMENTO, FALHA_BACKUP, FALHA_RESTAURACAO, SUCESSO, Alerta, Execucao)
from app.servicos import alertas, backup, retencao, saude
from conftest import AdaptadorFalso, CanalFalso, criar_alvo, rodar_backup


def test_sucesso_registra_tudo(db, usar_adaptador):
    fake = usar_adaptador(AdaptadorFalso(conteudo=b"abc"))
    alvo = criar_alvo(db)
    e = rodar_backup(db, alvo)
    assert e.status == SUCESSO and e.erro is None and e.etapa == "concluída"
    assert e.tamanho_bytes == 3
    assert e.sha256 == "ba7816bf8f01cfea414140de5dae2223b00361a396177a9cb410ff61f20015ad"   # sha256("abc")
    assert (retencao.pasta_do_alvo(alvo.id) / e.arquivo).read_bytes() == b"abc"
    assert e.duracao_backup_s is not None and e.duracao_restauracao_s is not None
    ver = json.loads(e.verificacao_json)
    assert ver["ok"] and ver["tabelas_verificadas"] == 2 and ver["linhas_verificadas"] == 35
    assert fake.temporarios_criados == fake.temporarios_apagados and len(fake.temporarios_criados) == 1


def test_falha_no_dump_nao_deixa_lixo(db, usar_adaptador):
    usar_adaptador(AdaptadorFalso(falha_dump=ErroAdaptador("senha incorreta")))
    alvo = criar_alvo(db)
    e = rodar_backup(db, alvo)
    assert e.status == FALHA_BACKUP and "senha incorreta" in e.erro and e.arquivo is None
    assert list(retencao.pasta_do_alvo(alvo.id).glob("*")) == []   # nem .parcial nem .dump


def test_arquivo_ilegivel_e_falha_de_restauracao(db, usar_adaptador):
    fake = usar_adaptador(AdaptadorFalso(falha_validar=ErroAdaptador("arquivo corrompido")))
    e = rodar_backup(db, criar_alvo(db))
    assert e.status == FALHA_RESTAURACAO and "corrompido" in e.erro
    assert e.arquivo and not e.apagado          # o arquivo fica, para análise
    assert fake.temporarios_criados == []       # nem criou banco temporário


def test_falha_ao_restaurar_ainda_apaga_o_banco_temporario(db, usar_adaptador):
    fake = usar_adaptador(AdaptadorFalso(falha_restaurar=ErroAdaptador("sem permissão")))
    e = rodar_backup(db, criar_alvo(db))
    assert e.status == FALHA_RESTAURACAO
    assert len(fake.temporarios_criados) == 1 and fake.temporarios_apagados == fake.temporarios_criados


def test_tabela_faltando_reprova(db, usar_adaptador):
    usar_adaptador(AdaptadorFalso(restaurado={"public.clientes": 10}))
    e = rodar_backup(db, criar_alvo(db))
    assert e.status == FALHA_RESTAURACAO and "public.pedidos" in e.erro
    assert json.loads(e.verificacao_json)["ausentes"] == ["public.pedidos"]


def test_linhas_divergentes_reprova(db, usar_adaptador):
    usar_adaptador(AdaptadorFalso(restaurado={"public.clientes": 10, "public.pedidos": 3}))
    e = rodar_backup(db, criar_alvo(db))
    assert e.status == FALHA_RESTAURACAO and "public.pedidos" in e.erro


def test_nao_conseguir_apagar_o_temporario_vira_aviso_e_nao_muda_o_resultado(db, usar_adaptador):
    usar_adaptador(AdaptadorFalso(falha_apagar=True))
    e = rodar_backup(db, criar_alvo(db))
    assert e.status == SUCESSO
    assert any("apague-o à mão" in a for a in json.loads(e.verificacao_json)["avisos"])


def test_erro_inesperado_vira_falha_e_nao_derruba_o_sistema(db, usar_adaptador):
    class Quebrado(AdaptadorFalso):
        def contar_linhas(self, banco=None):
            raise KeyError("bug")
    usar_adaptador(Quebrado())
    e = rodar_backup(db, criar_alvo(db))
    assert e.status == FALHA_BACKUP and "Erro inesperado" in e.erro


def test_nao_roda_dois_backups_do_mesmo_banco_ao_mesmo_tempo(db):
    alvo = criar_alvo(db)
    backup.iniciar_execucao(db, alvo, "MANUAL")
    with pytest.raises(ErroNegocio) as exc:
        backup.iniciar_execucao(db, alvo, "AGENDADA")
    assert exc.value.status == 409


def test_corrida_de_threads_so_uma_inicia(db):
    alvo = criar_alvo(db)
    resultados, barreira = [], threading.Barrier(8)

    def tentar():
        from app.db import SessaoLocal
        with SessaoLocal() as sessao:
            barreira.wait()
            try:
                backup.iniciar_execucao(sessao, sessao.get(type(alvo), alvo.id), "MANUAL")
                resultados.append("ok")
            except ErroNegocio:
                resultados.append("recusado")

    threads = [threading.Thread(target=tentar) for _ in range(8)]
    [t.start() for t in threads]
    [t.join() for t in threads]
    assert resultados.count("ok") == 1 and resultados.count("recusado") == 7


def test_execucao_interrompida_e_marcada_ao_reiniciar(db):
    alvo = criar_alvo(db)
    execucao = backup.iniciar_execucao(db, alvo, "MANUAL")
    assert backup.marcar_interrompidas(db) == 1
    db.refresh(execucao)
    assert execucao.status == FALHA_BACKUP and "Interrompido" in execucao.erro


def test_retencao_roda_depois_de_cada_execucao(db, usar_adaptador):
    usar_adaptador(AdaptadorFalso())
    alvo = criar_alvo(db, retencao_qtd=2)
    for _ in range(4):
        rodar_backup(db, alvo)
    assert len(list(retencao.pasta_do_alvo(alvo.id).glob("*.dump"))) == 2
    assert db.query(Execucao).filter_by(alvo_id=alvo.id).count() == 4   # o histórico não some


# --- alertas ---------------------------------------------------------------------------------------------
def test_falha_dispara_alerta_e_sucesso_seguinte_avisa_recuperacao(db, usar_adaptador):
    canal = CanalFalso()
    alertas.definir_canais([canal])
    alvo = criar_alvo(db, nome="Loja")
    usar_adaptador(AdaptadorFalso(falha_dump=ErroAdaptador("servidor fora do ar")))
    rodar_backup(db, alvo)
    assert len(canal.mensagens) == 1 and "[FALHA]" in canal.mensagens[0] and "Loja" in canal.mensagens[0]
    assert "servidor fora do ar" in canal.mensagens[0]

    usar_adaptador(AdaptadorFalso())
    rodar_backup(db, alvo)
    assert len(canal.mensagens) == 2 and "[OK]" in canal.mensagens[1]


def test_falha_de_restauracao_tem_texto_proprio(db, usar_adaptador):
    canal = CanalFalso()
    alertas.definir_canais([canal])
    usar_adaptador(AdaptadorFalso(restaurado={}))
    rodar_backup(db, criar_alvo(db))
    assert "NÃO restaurou" in canal.mensagens[0]


def test_alerta_repetido_e_suprimido_dentro_do_intervalo(db, usar_adaptador):
    canal = CanalFalso()
    alertas.definir_canais([canal])
    usar_adaptador(AdaptadorFalso(falha_dump=ErroAdaptador("fora do ar")))
    alvo = criar_alvo(db)
    for _ in range(3):
        rodar_backup(db, alvo)
    assert len(canal.mensagens) == 1                      # 3 falhas seguidas, 1 aviso só
    assert db.query(Alerta).filter_by(tipo=alertas.BACKUP_FALHOU).count() == 1


def test_canal_com_defeito_nao_derruba_o_backup_nem_os_outros(db, usar_adaptador):
    bom = CanalFalso()
    alertas.definir_canais([CanalFalso(falhar=True), bom])
    usar_adaptador(AdaptadorFalso(falha_dump=ErroAdaptador("x")))
    e = rodar_backup(db, criar_alvo(db))
    assert e.status == FALHA_BACKUP and len(bom.mensagens) == 1
    alerta = db.query(Alerta).one()
    assert alerta.enviado and "erro" in alerta.resultado and "enviado" in alerta.resultado


def test_sem_canal_o_alerta_fica_registrado_no_painel(db, usar_adaptador):
    alertas.definir_canais([])
    usar_adaptador(AdaptadorFalso(falha_dump=ErroAdaptador("x")))
    rodar_backup(db, criar_alvo(db))
    alerta = db.query(Alerta).one()
    assert not alerta.enviado and "nenhum canal" in alerta.resultado


def test_queda_brusca_de_tamanho_gera_alerta(db, usar_adaptador):
    canal = CanalFalso()
    alertas.definir_canais([canal])
    alvo = criar_alvo(db, variacao_tamanho_pct=50)
    usar_adaptador(AdaptadorFalso(conteudo=b"x" * 1000))
    rodar_backup(db, alvo)
    assert canal.mensagens == []                           # primeiro backup: nada a comparar
    usar_adaptador(AdaptadorFalso(conteudo=b"x" * 300))
    rodar_backup(db, alvo)
    assert len(canal.mensagens) == 1 and "diminuiu 70%" in canal.mensagens[0]


def test_variacao_pequena_nao_alerta(db, usar_adaptador):
    canal = CanalFalso()
    alertas.definir_canais([canal])
    alvo = criar_alvo(db)
    usar_adaptador(AdaptadorFalso(conteudo=b"x" * 1000))
    rodar_backup(db, alvo)
    usar_adaptador(AdaptadorFalso(conteudo=b"x" * 1100))
    rodar_backup(db, alvo)
    assert canal.mensagens == []


def test_atraso_dispara_alerta(db):
    from datetime import timedelta
    from app.models import agora
    canal = CanalFalso()
    alertas.definir_canais([canal])
    alvo = criar_alvo(db, intervalo_minutos=60)
    antigo = agora() - timedelta(hours=5)
    db.add(Execucao(alvo_id=alvo.id, status=SUCESSO, iniciado_em=antigo, finalizado_em=antigo))
    db.commit()
    alertas.avaliar_atrasos(db)
    alertas.avaliar_atrasos(db)   # segunda chamada é suprimida
    assert len(canal.mensagens) == 1 and "[ATRASO]" in canal.mensagens[0]


def test_telegram_nao_vaza_o_token_no_erro():
    import httpx
    transporte = httpx.MockTransport(lambda req: httpx.Response(401, text="Unauthorized"))
    canal = alertas.CanalTelegram("TOKEN-SECRETO-123", "42", cliente=httpx.Client(transport=transporte))
    with pytest.raises(RuntimeError) as exc:
        canal.enviar("oi")
    assert "TOKEN-SECRETO-123" not in str(exc.value) and "401" in str(exc.value)


def test_telegram_envia_para_o_chat_certo():
    import httpx
    vistos = []

    def tratar(req: httpx.Request):
        vistos.append((str(req.url), json.loads(req.content)))
        return httpx.Response(200, json={"ok": True})

    alertas.CanalTelegram("T", "99", cliente=httpx.Client(transport=httpx.MockTransport(tratar))).enviar("olá")
    assert vistos[0][0].endswith("/botT/sendMessage") and vistos[0][1]["chat_id"] == "99"


def test_buscar_chat_id():
    import httpx
    resposta = {"ok": True, "result": [{"message": {"chat": {"id": 123, "first_name": "Arthur"}}},
                                       {"message": {"chat": {"id": 123, "first_name": "Arthur"}}}]}
    cliente = httpx.Client(transport=httpx.MockTransport(lambda req: httpx.Response(200, json=resposta)))
    assert alertas.buscar_chat_id("T", cliente) == [("123", "Arthur")]
