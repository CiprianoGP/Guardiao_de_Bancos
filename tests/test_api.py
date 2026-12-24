"""API: login, cadastro de bancos, segurança e execução manual."""
import jwt
import pytest
from sqlalchemy import text

from app import config
from app.crypto import decifrar
from app.db import engine
from app.models import Alvo, Execucao
from app.servicos import alertas, backup
from conftest import AdaptadorFalso, CanalFalso

DADOS = {"nome": "Loja", "host": "127.0.0.1", "porta": 5432, "banco": "loja", "usuario": "leitor",
         "senha": "senha-super-secreta", "intervalo_minutos": 60, "retencao_qtd": 3}


def _criar(cliente, auth, **extra):
    r = cliente.post("/api/alvos", json={**DADOS, **extra}, headers=auth)
    assert r.status_code == 201, r.text
    return r.json()


# --- login --------------------------------------------------------------------------------------------
@pytest.mark.parametrize("metodo,rota", [("get", "/api/alvos"), ("post", "/api/alvos"), ("get", "/api/alvos/1"),
                                         ("post", "/api/alvos/1/executar"), ("delete", "/api/alvos/1"),
                                         ("get", "/api/sistema"), ("get", "/api/alertas"),
                                         ("post", "/api/alertas/teste"), ("get", "/api/execucoes/1"),
                                         ("get", "/api/auth/eu")])
def test_toda_rota_exige_login(cliente, metodo, rota):
    resposta = getattr(cliente, metodo)(rota)
    assert resposta.status_code == 401, rota


def test_login_certo_e_errado(cliente, auth):
    ok = cliente.post("/api/auth/entrar", json={"email": "ADMIN@teste.com", "senha": "senha-de-teste-123"})
    assert ok.status_code == 200 and "senha" not in ok.text.lower().replace("senha-de-teste", "")
    errada = cliente.post("/api/auth/entrar", json={"email": "admin@teste.com", "senha": "errada"})
    inexistente = cliente.post("/api/auth/entrar", json={"email": "ninguem@teste.com", "senha": "errada"})
    assert errada.status_code == inexistente.status_code == 401
    assert errada.json() == inexistente.json()   # não revela se o e-mail existe


def test_bloqueio_depois_de_varias_tentativas(cliente, auth):
    for _ in range(5):
        assert cliente.post("/api/auth/entrar", json={"email": "admin@teste.com", "senha": "x"}).status_code == 401
    assert cliente.post("/api/auth/entrar", json={"email": "admin@teste.com", "senha": "senha-de-teste-123"}
                        ).status_code == 429


def test_tokens_adulterados_sao_recusados(cliente, auth):
    forjado = jwt.encode({"sub": "1"}, "outra-chave-qualquer-com-mais-de-32-caracteres", algorithm="HS256")
    sem_assinatura = jwt.encode({"sub": "1"}, key="", algorithm="none")
    expirado = jwt.encode({"sub": "1", "exp": 1}, config.segredo_jwt(), algorithm="HS256")
    for token in (forjado, sem_assinatura, expirado, "lixo"):
        r = cliente.get("/api/alvos", headers={"Authorization": f"Bearer {token}"})
        assert r.status_code == 401, token


# --- cadastro de bancos ----------------------------------------------------------------------------------------
def test_senha_nunca_volta_na_api_e_fica_cifrada_no_banco(cliente, auth):
    criado = _criar(cliente, auth, usuario_restore="restaurador", senha_restore="outra-senha-secreta")
    for resposta in (criado, cliente.get("/api/alvos", headers=auth).text,
                     cliente.get(f"/api/alvos/{criado['id']}", headers=auth).text):
        assert "senha-super-secreta" not in str(resposta) and "outra-senha-secreta" not in str(resposta)
    assert criado["tem_senha_restore"] is True
    with engine.connect() as con:
        cifrada = con.execute(text("select senha_cifrada from alvos")).scalar_one()
    assert cifrada != "senha-super-secreta" and "secreta" not in cifrada
    assert decifrar(cifrada) == "senha-super-secreta"


@pytest.mark.parametrize("campo,valor", [
    ("host", "-h evil"), ("host", "a;rm -rf /"), ("host", "meu servidor"), ("banco", "-fmeu"),
    ("banco", 'loja"; drop'), ("usuario", "--help"), ("usuario_restore", "a b"), ("porta", 0), ("porta", 70000),
    ("nome", "   "), ("intervalo_minutos", 0), ("retencao_qtd", 0), ("tipo", "oracle"),
])
def test_entradas_perigosas_ou_invalidas_sao_recusadas(cliente, auth, campo, valor):
    r = cliente.post("/api/alvos", json={**DADOS, campo: valor}, headers=auth)
    assert r.status_code == 422, (campo, valor, r.text)


def test_senha_e_obrigatoria_ao_criar(cliente, auth):
    dados = {k: v for k, v in DADOS.items() if k != "senha"}
    assert cliente.post("/api/alvos", json=dados, headers=auth).status_code == 422


def test_nome_duplicado(cliente, auth):
    _criar(cliente, auth)
    assert cliente.post("/api/alvos", json=DADOS, headers=auth).status_code == 409


def test_editar_sem_senha_mantem_a_senha(cliente, auth, db):
    alvo = _criar(cliente, auth)
    sem_senha = {k: v for k, v in DADOS.items() if k != "senha"}
    r = cliente.put(f"/api/alvos/{alvo['id']}", json={**sem_senha, "retencao_qtd": 9}, headers=auth)
    assert r.status_code == 200 and r.json()["retencao_qtd"] == 9
    assert decifrar(db.get(Alvo, alvo["id"]).senha_cifrada) == "senha-super-secreta"


def test_pausar_e_retomar(cliente, auth):
    alvo = _criar(cliente, auth)
    r = cliente.post(f"/api/alvos/{alvo['id']}/ativo", json={"ativo": False}, headers=auth)
    assert r.json()["estado"] == "pausado"
    assert cliente.post(f"/api/alvos/{alvo['id']}/ativo", json={"ativo": True}, headers=auth).json()["estado"] == "sem_backup"


def test_banco_inexistente_da_404(cliente, auth):
    assert cliente.get("/api/alvos/999", headers=auth).status_code == 404
    assert cliente.post("/api/alvos/999/executar", headers=auth).status_code == 404


# --- execução --------------------------------------------------------------------------------------------------
@pytest.fixture
def sincrono(monkeypatch, usar_adaptador):
    """Executa o backup na hora (sem thread) para o teste poder conferir o resultado."""
    monkeypatch.setattr(backup, "disparar_em_segundo_plano", backup.processar_execucao)
    return usar_adaptador


def test_executar_agora_e_consultar_historico(cliente, auth, sincrono):
    sincrono(AdaptadorFalso())
    alvo = _criar(cliente, auth)
    r = cliente.post(f"/api/alvos/{alvo['id']}/executar", headers=auth)
    assert r.status_code == 202
    resumo = cliente.get(f"/api/alvos/{alvo['id']}", headers=auth).json()
    assert resumo["estado"] == "ok" and resumo["ultimo_restauravel_em"] and resumo["backups_em_disco"] == 1
    assert [h["status"] for h in resumo["historico"]] == ["SUCESSO"]
    lista = cliente.get(f"/api/alvos/{alvo['id']}/execucoes", headers=auth).json()
    assert lista[0]["status"] == "SUCESSO" and lista[0]["arquivo_existe"]
    detalhe = cliente.get(f"/api/execucoes/{lista[0]['id']}", headers=auth).json()
    assert detalhe["verificacao"]["ok"] and len(detalhe["sha256"]) == 64
    serie = cliente.get(f"/api/alvos/{alvo['id']}/serie", headers=auth).json()
    assert len(serie) == 1 and serie[0]["tamanho_bytes"] > 0


def test_falha_aparece_no_resumo(cliente, auth, sincrono):
    sincrono(AdaptadorFalso(restaurado={}))
    alvo = _criar(cliente, auth)
    cliente.post(f"/api/alvos/{alvo['id']}/executar", headers=auth)
    resumo = cliente.get(f"/api/alvos/{alvo['id']}", headers=auth).json()
    assert resumo["estado"] == "falha" and "não voltaram" in resumo["motivo"]


def test_segundo_backup_simultaneo_da_409(cliente, auth, db, monkeypatch):
    monkeypatch.setattr(backup, "disparar_em_segundo_plano", lambda _id: None)   # fica "em andamento"
    alvo = _criar(cliente, auth)
    assert cliente.post(f"/api/alvos/{alvo['id']}/executar", headers=auth).status_code == 202
    assert cliente.post(f"/api/alvos/{alvo['id']}/executar", headers=auth).status_code == 409
    assert cliente.delete(f"/api/alvos/{alvo['id']}", headers=auth).status_code == 409


def test_apagar_remove_historico_e_arquivos(cliente, auth, db, sincrono):
    sincrono(AdaptadorFalso())
    alvo = _criar(cliente, auth)
    cliente.post(f"/api/alvos/{alvo['id']}/executar", headers=auth)
    pasta = config.BACKUPS / str(alvo["id"])
    assert pasta.exists()
    assert cliente.delete(f"/api/alvos/{alvo['id']}", headers=auth).status_code == 204
    assert not pasta.exists() and db.query(Execucao).count() == 0


# --- sistema e alertas -------------------------------------------------------------------------------------------
def test_diagnostico(cliente, auth):
    r = cliente.get("/api/sistema", headers=auth).json()
    assert set(r["ferramentas"]) == {"pg_dump", "pg_restore", "psql"} and r["disco_livre_bytes"] > 0
    assert r["agendador_ativo"] is False


def test_alerta_de_teste(cliente, auth):
    canal = CanalFalso()
    alertas.definir_canais([canal])
    r = cliente.post("/api/alertas/teste", headers=auth).json()
    assert r["enviado"] and "[TESTE]" in canal.mensagens[0]
    assert cliente.get("/api/alertas", headers=auth).json()[0]["tipo"] == "TESTE"


def test_alerta_de_teste_sem_canal_explica_o_que_falta(cliente, auth):
    alertas.definir_canais([])
    r = cliente.post("/api/alertas/teste", headers=auth).json()
    assert not r["enviado"] and "nenhum canal" in r["resultado"]


def test_cabecalhos_de_seguranca(cliente, auth):
    r = cliente.get("/api/alvos", headers=auth)
    assert r.headers["x-content-type-options"] == "nosniff" and r.headers["x-frame-options"] == "DENY"
    assert r.headers["cache-control"] == "no-store"


def test_painel_e_servido_com_mime_de_javascript(cliente):
    assert cliente.get("/").status_code == 200
    js = cliente.get("/js/main.js")
    assert js.status_code == 200 and js.headers["content-type"].startswith("text/javascript")
