"""Comparação de contagens: a regra que decide se um backup 'vale'."""
from app.servicos.verificacao import comparar_contagens, resumir_falha


def test_tudo_igual_passa():
    r = comparar_contagens({"public.a": 10}, {"public.a": 10}, {"public.a": 10})
    assert r.ok and r.tabelas_verificadas == 1 and r.linhas_verificadas == 10


def test_tabela_que_nao_voltou_reprova():
    r = comparar_contagens({"public.a": 1, "public.b": 2}, {"public.a": 1, "public.b": 2}, {"public.a": 1})
    assert not r.ok and r.ausentes == ["public.b"]
    assert "public.b" in resumir_falha(r)


def test_linhas_a_menos_reprova():
    r = comparar_contagens({"public.a": 100}, {"public.a": 100}, {"public.a": 60})
    assert not r.ok and r.divergentes[0]["linhas_restauradas"] == 60


def test_linhas_a_mais_tambem_reprova():
    r = comparar_contagens({"public.a": 100}, {"public.a": 100}, {"public.a": 140})
    assert not r.ok


def test_banco_que_cresceu_durante_o_backup_passa():
    # antes 100, depois 130: o dump é uma foto no meio; restaurar 115 é perfeitamente normal
    r = comparar_contagens({"public.a": 100}, {"public.a": 130}, {"public.a": 115})
    assert r.ok


def test_banco_que_encolheu_durante_o_backup_passa():
    r = comparar_contagens({"public.a": 100}, {"public.a": 80}, {"public.a": 90})
    assert r.ok


def test_fora_do_intervalo_reprova_mesmo_com_crescimento():
    r = comparar_contagens({"public.a": 100}, {"public.a": 130}, {"public.a": 131})
    assert not r.ok


def test_tolerancia_percentual():
    assert not comparar_contagens({"public.a": 1000}, {"public.a": 1000}, {"public.a": 1004}).ok
    assert comparar_contagens({"public.a": 1000}, {"public.a": 1000}, {"public.a": 1004}, tolerancia_pct=1).ok
    assert not comparar_contagens({"public.a": 1000}, {"public.a": 1000}, {"public.a": 1100}, tolerancia_pct=1).ok


def test_tabela_criada_no_meio_do_backup_e_ignorada_com_aviso():
    r = comparar_contagens({"public.a": 1}, {"public.a": 1, "public.nova": 5}, {"public.a": 1})
    assert r.ok and any("public.nova" in a for a in r.avisos)


def test_tabela_extra_na_restauracao_so_gera_aviso():
    r = comparar_contagens({"public.a": 1}, {"public.a": 1}, {"public.a": 1, "public.extra": 3})
    assert r.ok and any("public.extra" in a for a in r.avisos)


def test_banco_sem_tabelas_passa_com_aviso():
    r = comparar_contagens({}, {}, {})
    assert r.ok and r.avisos


def test_resumo_limita_o_tamanho_da_mensagem():
    antes = {f"public.t{i}": 10 for i in range(20)}
    r = comparar_contagens(antes, antes, {k: 0 for k in antes})
    assert not r.ok and "+17 tabelas" in resumir_falha(r)
