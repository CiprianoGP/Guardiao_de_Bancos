"""Estado de cada banco, agendamento e retenção."""
from datetime import timedelta

from app import config
from app.models import EM_ANDAMENTO, FALHA_BACKUP, FALHA_RESTAURACAO, SUCESSO, Execucao, agora
from app.servicos import retencao, saude
from conftest import criar_alvo


def _exec(db, alvo, status, minutos_atras=0, **extra) -> Execucao:
    inicio = agora() - timedelta(minutes=minutos_atras)
    e = Execucao(alvo_id=alvo.id, status=status, iniciado_em=inicio,
                 finalizado_em=None if status == EM_ANDAMENTO else inicio + timedelta(minutes=1), **extra)
    db.add(e)
    db.commit()
    return e


# --- agendamento -------------------------------------------------------------------------------
def test_sem_historico_esta_devido(db):
    assert saude.esta_devido(criar_alvo(db), None, agora())


def test_pausado_nunca_esta_devido(db):
    assert not saude.esta_devido(criar_alvo(db, ativo=False), None, agora())


def test_nao_inicia_se_ja_ha_um_em_andamento(db):
    alvo = criar_alvo(db)
    assert not saude.esta_devido(alvo, _exec(db, alvo, EM_ANDAMENTO, 500), agora())


def test_respeita_o_intervalo(db):
    alvo = criar_alvo(db, intervalo_minutos=60)
    assert not saude.esta_devido(alvo, _exec(db, alvo, SUCESSO, 30), agora())
    assert saude.esta_devido(alvo, _exec(db, alvo, SUCESSO, 61), agora())


def test_depois_de_falha_tenta_de_novo_mais_cedo(db):
    alvo = criar_alvo(db, intervalo_minutos=1440)
    espera = config.REPETIR_APOS_FALHA_MIN
    assert not saude.esta_devido(alvo, _exec(db, alvo, FALHA_BACKUP, espera - 5), agora())
    assert saude.esta_devido(alvo, _exec(db, alvo, FALHA_BACKUP, espera + 1), agora())


def test_proxima_execucao_calculada(db):
    alvo = criar_alvo(db, intervalo_minutos=60)
    ultima = _exec(db, alvo, SUCESSO, 20)
    proxima = saude.quando_sera_a_proxima(alvo, ultima, agora())
    assert timedelta(minutes=39) < proxima - agora() < timedelta(minutes=41)
    assert saude.quando_sera_a_proxima(criar_alvo(db, nome="outro", ativo=False), None, agora()) is None


# --- estados -------------------------------------------------------------------------------------
def test_estados(db):
    alvo = criar_alvo(db, intervalo_minutos=60)
    assert saude.estado_do_alvo(db, alvo, agora())["estado"] == "sem_backup"

    _exec(db, alvo, SUCESSO, 10)
    assert saude.estado_do_alvo(db, alvo, agora())["estado"] == "ok"

    e = _exec(db, alvo, FALHA_RESTAURACAO, 5, erro="tabela x não voltou")
    estado = saude.estado_do_alvo(db, alvo, agora())
    assert estado["estado"] == "falha" and "tabela x não voltou" in estado["motivo"]

    e.status = EM_ANDAMENTO
    db.commit()
    assert saude.estado_do_alvo(db, alvo, agora())["estado"] == "em_andamento"

    alvo.ativo = False
    assert saude.estado_do_alvo(db, alvo, agora())["estado"] == "pausado"


def test_atrasado_quando_o_ultimo_bom_e_antigo_demais(db):
    alvo = criar_alvo(db, intervalo_minutos=60)   # limite: 60*1.5 + 10 = 100 min
    _exec(db, alvo, SUCESSO, 95)
    assert saude.estado_do_alvo(db, alvo, agora())["estado"] == "ok"
    _exec(db, alvo, SUCESSO, 130)
    db.query(Execucao).filter(Execucao.iniciado_em > agora() - timedelta(minutes=120)).delete()
    db.commit()
    assert saude.estado_do_alvo(db, alvo, agora())["estado"] == "atrasado"


def test_variacao_de_tamanho(db):
    alvo = criar_alvo(db)
    assert saude.variacao_de_tamanho_pct(db, alvo.id) is None
    _exec(db, alvo, SUCESSO, 120, tamanho_bytes=1000)
    assert saude.variacao_de_tamanho_pct(db, alvo.id) is None
    _exec(db, alvo, SUCESSO, 60, tamanho_bytes=400)
    assert round(saude.variacao_de_tamanho_pct(db, alvo.id)) == -60


# --- retenção ----------------------------------------------------------------------------------------
def _com_arquivo(db, alvo, status, minutos_atras) -> Execucao:
    pasta = retencao.pasta_do_alvo(alvo.id)
    pasta.mkdir(parents=True, exist_ok=True)
    nome = f"b{minutos_atras}.dump"
    (pasta / nome).write_bytes(b"x")
    return _exec(db, alvo, status, minutos_atras, arquivo=nome, tamanho_bytes=1)


def test_mantem_so_os_n_mais_recentes(db):
    alvo = criar_alvo(db, retencao_qtd=2)
    for m in (50, 40, 30, 20, 10):
        _com_arquivo(db, alvo, SUCESSO, m)
    removidos = retencao.aplicar_retencao(db, alvo)
    assert len(removidos) == 3
    restantes = sorted(p.name for p in retencao.pasta_do_alvo(alvo.id).iterdir())
    assert restantes == ["b10.dump", "b20.dump"]
    assert db.query(Execucao).filter_by(alvo_id=alvo.id, apagado=True).count() == 3   # histórico continua


def test_nunca_apaga_o_ultimo_backup_restauravel(db):
    alvo = criar_alvo(db, retencao_qtd=2)
    bom = _com_arquivo(db, alvo, SUCESSO, 100)
    for m in (30, 20, 10):
        _com_arquivo(db, alvo, FALHA_RESTAURACAO, m)   # só falhas recentes
    retencao.aplicar_retencao(db, alvo)
    assert (retencao.pasta_do_alvo(alvo.id) / "b100.dump").exists()
    db.refresh(bom)
    assert not bom.apagado


def test_retencao_nao_mexe_em_outros_bancos(db):
    a, b = criar_alvo(db, retencao_qtd=1), criar_alvo(db, nome="B", retencao_qtd=1)
    for m in (20, 10):
        _com_arquivo(db, a, SUCESSO, m)
    _com_arquivo(db, b, SUCESSO, 30)
    retencao.aplicar_retencao(db, a)
    assert (retencao.pasta_do_alvo(b.id) / "b30.dump").exists()


def test_nome_de_arquivo_malicioso_nao_sai_da_pasta(db):
    alvo = criar_alvo(db)
    e = _exec(db, alvo, SUCESSO, 5, arquivo="../../../etc/passwd")
    caminho = retencao.caminho_do_arquivo(e)
    assert caminho.parent == retencao.pasta_do_alvo(alvo.id) and caminho.name == "passwd"
