"""Testes de integração com um PostgreSQL de verdade.

Rodam só se a variável GUARDIAO_TEST_PG estiver definida, no formato  host:porta:usuario:senha
(o usuário precisa ser superusuário, porque os testes criam bancos e papéis descartáveis).
Exemplo:  GUARDIAO_TEST_PG=127.0.0.1:5432:postgres:minha-senha pytest
"""
import json
import os
import secrets
import subprocess

import pytest

from app.adaptadores import adaptador_do_alvo
from app.adaptadores.base import Conexao, ErroAdaptador
from app.adaptadores.postgres import AdaptadorPostgres, localizar_ferramenta
from app.models import FALHA_BACKUP, FALHA_RESTAURACAO, SUCESSO, Execucao
from app.servicos import retencao
from conftest import criar_alvo, rodar_backup

CONFIG = os.environ.get("GUARDIAO_TEST_PG", "")
if not CONFIG:
    pytest.skip("GUARDIAO_TEST_PG não definida (testes com PostgreSQL real)", allow_module_level=True)
HOST, PORTA, SUPER, SENHA_SUPER = CONFIG.split(":", 3)
PORTA = int(PORTA)
if not localizar_ferramenta("psql") or not localizar_ferramenta("pg_dump"):
    pytest.skip("ferramentas do PostgreSQL não encontradas", allow_module_level=True)


def sql(banco: str, comando: str, usuario: str = SUPER, senha: str = SENHA_SUPER) -> str:
    r = subprocess.run(
        [localizar_ferramenta("psql"), "-X", "-q", "-A", "-t", "-v", "ON_ERROR_STOP=1",
         "-h", HOST, "-p", str(PORTA), "-U", usuario, "-d", banco, "-c", comando],
        env={**os.environ, "PGPASSWORD": senha}, capture_output=True, text=True)
    assert r.returncode == 0, r.stderr
    return r.stdout.strip()


def bancos_temporarios() -> list[str]:
    saida = sql("postgres", "SELECT datname FROM pg_database WHERE datname LIKE 'guardiao_tmp_%'")
    return saida.splitlines() if saida else []


@pytest.fixture(scope="module")
def origem():
    """Um banco de verdade, com nomes de tabela difíceis, e os dois papéis recomendados no README."""
    sufixo = secrets.token_hex(3)
    banco, leitor, restaurador = f"gtest_{sufixo}", f"gtest_leitor_{sufixo}", f"gtest_rest_{sufixo}"
    senha_papeis = secrets.token_hex(8)
    sql("postgres", f"CREATE DATABASE {banco}")
    sql(banco, 'CREATE TABLE clientes (id serial PRIMARY KEY, nome text NOT NULL)')
    sql(banco, "INSERT INTO clientes (nome) SELECT 'cliente ' || g FROM generate_series(1, 200) g")
    sql(banco, 'CREATE TABLE "Pedidos Grandes" (id serial PRIMARY KEY, "Valor Total" numeric)')
    sql(banco, 'INSERT INTO "Pedidos Grandes" ("Valor Total") SELECT g * 1.5 FROM generate_series(1, 50) g')
    sql(banco, 'CREATE TABLE "aspas""duplas" (x int)')
    sql(banco, 'INSERT INTO "aspas""duplas" VALUES (1), (2), (3)')
    sql(banco, "CREATE SCHEMA financeiro")
    sql(banco, "CREATE TABLE financeiro.lancamentos (id int, descricao text)")
    sql(banco, "INSERT INTO financeiro.lancamentos SELECT g, 'lançamento ç ã ' || g FROM generate_series(1, 120) g")
    sql(banco, "CREATE TABLE vazia (id int)")
    sql("postgres", f"CREATE ROLE {leitor} LOGIN PASSWORD '{senha_papeis}' IN ROLE pg_read_all_data")
    sql("postgres", f"CREATE ROLE {restaurador} LOGIN CREATEDB PASSWORD '{senha_papeis}'")
    sql("postgres", f"GRANT CONNECT ON DATABASE {banco} TO {leitor}")
    yield {"banco": banco, "leitor": leitor, "restaurador": restaurador, "senha": senha_papeis,
           "esperado": {"public.clientes": 200, "public.Pedidos Grandes": 50, 'public.aspas"duplas': 3,
                        "financeiro.lancamentos": 120, "public.vazia": 0}}
    sql("postgres", f"DROP DATABASE IF EXISTS {banco} WITH (FORCE)")
    sql("postgres", f"DROP ROLE IF EXISTS {leitor}")
    sql("postgres", f"DROP ROLE IF EXISTS {restaurador}")


def _alvo(db, origem, **extra):
    from app.crypto import cifrar
    dados = dict(host=HOST, porta=PORTA, banco=origem["banco"], usuario=SUPER, senha_cifrada=cifrar(SENHA_SUPER))
    dados.update(extra)
    return criar_alvo(db, **dados)


def _conexao(banco, usuario=SUPER, senha=SENHA_SUPER):
    return Conexao(HOST, PORTA, banco, usuario, senha)


# --- conexão e mensagens de erro -----------------------------------------------------------------------------
def test_testar_devolve_a_versao(origem):
    versao = AdaptadorPostgres(_conexao(origem["banco"]), _conexao("postgres")).testar()
    assert versao.startswith(("16", "17", "18"))


def test_senha_errada_tem_mensagem_amigavel(origem):
    with pytest.raises(ErroAdaptador) as exc:
        AdaptadorPostgres(_conexao(origem["banco"], senha="errada"), _conexao("postgres")).testar()
    assert "usuário ou senha incorretos" in str(exc.value).lower()
    assert "errada" not in str(exc.value)


def test_banco_inexistente_tem_mensagem_amigavel(origem):
    with pytest.raises(ErroAdaptador) as exc:
        AdaptadorPostgres(_conexao("nao_existe_mesmo"), _conexao("postgres")).testar()
    assert "não existe" in str(exc.value)


def test_servidor_fora_do_ar_tem_mensagem_amigavel(origem):
    with pytest.raises(ErroAdaptador) as exc:
        AdaptadorPostgres(Conexao(HOST, 1, origem["banco"], SUPER, "x"), _conexao("postgres")).testar()
    assert "conectar" in str(exc.value)


def test_papel_sem_createdb_e_recusado_no_teste_de_conexao(origem):
    # o leitor recomendado NÃO pode criar bancos; usá-lo como restaurador precisa ser avisado cedo
    leitor = _conexao("postgres", origem["leitor"], origem["senha"])
    with pytest.raises(ErroAdaptador) as exc:
        AdaptadorPostgres(_conexao(origem["banco"], origem["leitor"], origem["senha"]), leitor).testar()
    assert "CREATEDB" in str(exc.value)


# --- contagem ------------------------------------------------------------------------------------------------
def test_contagem_com_nomes_dificeis(origem):
    contagem = AdaptadorPostgres(_conexao(origem["banco"]), _conexao("postgres")).contar_linhas()
    assert contagem == origem["esperado"]


# --- fluxo completo --------------------------------------------------------------------------------------------
def test_backup_completo_com_papeis_recomendados(db, origem):
    """pg_read_all_data para ler + papel CREATEDB para restaurar: o cenário que o README recomenda."""
    from app.crypto import cifrar
    alvo = criar_alvo(db, host=HOST, porta=PORTA, banco=origem["banco"], usuario=origem["leitor"],
                      senha_cifrada=cifrar(origem["senha"]), usuario_restore=origem["restaurador"],
                      senha_restore_cifrada=cifrar(origem["senha"]))
    adaptador_do_alvo(alvo).testar()
    antes = set(bancos_temporarios())
    e = rodar_backup(db, alvo)
    assert e.status == SUCESSO, e.erro
    ver = json.loads(e.verificacao_json)
    assert ver["ok"] and ver["tabelas_verificadas"] == 5 and ver["linhas_verificadas"] == 373
    arquivo = retencao.pasta_do_alvo(alvo.id) / e.arquivo
    import hashlib
    assert hashlib.sha256(arquivo.read_bytes()).hexdigest() == e.sha256 and e.tamanho_bytes == arquivo.stat().st_size
    assert set(bancos_temporarios()) == antes          # nenhum banco temporário sobrando


def test_backup_completo_com_superusuario(db, origem):
    e = rodar_backup(db, _alvo(db, origem))
    assert e.status == SUCESSO, e.erro


def test_arquivo_truncado_e_pego_antes_de_restaurar(db, origem, monkeypatch):
    alvo = _alvo(db, origem)
    real = AdaptadorPostgres.dump

    def dump_truncado(self, destino):
        real(self, destino)
        destino.write_bytes(destino.read_bytes()[: destino.stat().st_size // 3])
    monkeypatch.setattr(AdaptadorPostgres, "dump", dump_truncado)
    antes = set(bancos_temporarios())
    e = rodar_backup(db, alvo)
    assert e.status == FALHA_RESTAURACAO and "corrompido" in e.erro
    assert set(bancos_temporarios()) == antes


def test_restauracao_que_perde_dados_e_reprovada(db, origem, monkeypatch):
    """Simula um restore que 'esquece' linhas: o backup existe, mas NÃO restaura o que deveria."""
    alvo = _alvo(db, origem)
    real = AdaptadorPostgres.restaurar

    def restaurar_e_estragar(self, arquivo, banco_temporario):
        avisos = real(self, arquivo, banco_temporario)
        sql(banco_temporario, "DELETE FROM clientes WHERE id > 100")
        return avisos
    monkeypatch.setattr(AdaptadorPostgres, "restaurar", restaurar_e_estragar)
    antes = set(bancos_temporarios())
    e = rodar_backup(db, alvo)
    assert e.status == FALHA_RESTAURACAO and "public.clientes" in e.erro
    assert set(bancos_temporarios()) == antes           # apagou o temporário mesmo reprovando


def test_senha_errada_vira_falha_de_backup_e_nao_deixa_lixo(db, origem):
    from app.crypto import cifrar
    alvo = _alvo(db, origem, senha_cifrada=cifrar("senha-errada"))
    e = rodar_backup(db, alvo)
    assert e.status == FALHA_BACKUP and "usuário ou senha incorretos" in e.erro.lower()
    assert list(retencao.pasta_do_alvo(alvo.id).glob("*")) == []


def test_banco_com_linhas_mudando_durante_o_backup_passa(db, origem):
    """Escrever no banco entre o 'antes' e o 'depois' é normal; o intervalo aceito cobre isso."""
    alvo = _alvo(db, origem)
    sql(origem["banco"], "INSERT INTO clientes (nome) VALUES ('novo')")
    try:
        assert rodar_backup(db, alvo).status == SUCESSO
    finally:
        sql(origem["banco"], "DELETE FROM clientes WHERE nome = 'novo'")


def test_retencao_com_execucoes_reais(db, origem):
    alvo = _alvo(db, origem, retencao_qtd=2)
    for _ in range(3):
        assert rodar_backup(db, alvo).status == SUCESSO
    assert len(list(retencao.pasta_do_alvo(alvo.id).glob("*.dump"))) == 2
    assert db.query(Execucao).filter_by(alvo_id=alvo.id, apagado=True).count() == 1


def test_nunca_apaga_banco_que_nao_criou(origem):
    adaptador = AdaptadorPostgres(_conexao(origem["banco"]), _conexao("postgres"))
    adaptador.apagar_banco_temporario(origem["banco"])     # nome sem o prefixo: ignorado
    assert sql("postgres", f"SELECT count(*) FROM pg_database WHERE datname = '{origem['banco']}'") == "1"
    with pytest.raises(ErroAdaptador):
        adaptador.restaurar(__import__("pathlib").Path("x.dump"), origem["banco"])


# --- falhas parciais (as mais perigosas: o programa gera arquivo, mas o backup está incompleto) -----------------
def test_dump_com_permissao_faltando_nao_conta_como_backup_bom(db, origem):
    """pg_dump sai com erro mas deixa um arquivo parcial; isso NUNCA pode virar 'SUCESSO'."""
    from app.crypto import cifrar
    sufixo = secrets.token_hex(3)
    parcial = f"gtest_parcial_{sufixo}"
    sql("postgres", f"CREATE ROLE {parcial} LOGIN PASSWORD '{origem['senha']}'")
    try:
        sql(origem["banco"], f"GRANT USAGE ON SCHEMA public TO {parcial}")
        sql(origem["banco"], f"GRANT SELECT ON clientes TO {parcial}")      # só uma tabela de cinco
        alvo = criar_alvo(db, host=HOST, porta=PORTA, banco=origem["banco"], usuario=parcial,
                          senha_cifrada=cifrar(origem["senha"]), usuario_restore=SUPER,
                          senha_restore_cifrada=cifrar(SENHA_SUPER))
        e = rodar_backup(db, alvo)
        assert e.status == FALHA_BACKUP and "permiss" in e.erro.lower()
        assert list(retencao.pasta_do_alvo(alvo.id).glob("*.dump")) == []    # o arquivo parcial não fica
    finally:
        sql(origem["banco"], f"REVOKE ALL ON ALL TABLES IN SCHEMA public FROM {parcial}")
        sql(origem["banco"], f"REVOKE USAGE ON SCHEMA public FROM {parcial}")
        sql("postgres", f"DROP ROLE {parcial}")


def test_restauracao_com_falha_grave_vira_erro_do_adaptador(origem, tmp_path):
    adaptador = AdaptadorPostgres(_conexao(origem["banco"]), _conexao("postgres"))
    arquivo = tmp_path / "ok.dump"
    adaptador.dump(arquivo)
    with pytest.raises(ErroAdaptador) as exc:
        adaptador.restaurar(arquivo, "guardiao_tmp_000000000000")           # banco que não existe
    assert "não existe" in str(exc.value)


def test_pg_dump_com_erro_nunca_e_aceito_mesmo_deixando_arquivo(origem, tmp_path):
    """Direto no adaptador: o código de saída do pg_dump precisa ser respeitado."""
    sufixo = secrets.token_hex(3)
    parcial = f"gtest_dump_{sufixo}"
    sql("postgres", f"CREATE ROLE {parcial} LOGIN PASSWORD '{origem['senha']}'")
    try:
        sql(origem["banco"], f"GRANT USAGE ON SCHEMA public TO {parcial}")
        sql(origem["banco"], f"GRANT SELECT ON clientes TO {parcial}")
        adaptador = AdaptadorPostgres(_conexao(origem["banco"], parcial, origem["senha"]), _conexao("postgres"))
        with pytest.raises(ErroAdaptador) as exc:
            adaptador.dump(tmp_path / "parcial.dump")
        assert "permiss" in str(exc.value).lower()
    finally:
        sql(origem["banco"], f"REVOKE ALL ON ALL TABLES IN SCHEMA public FROM {parcial}")
        sql(origem["banco"], f"REVOKE USAGE ON SCHEMA public FROM {parcial}")
        sql("postgres", f"DROP ROLE {parcial}")
