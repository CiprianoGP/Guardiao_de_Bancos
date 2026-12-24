from app.adaptadores.postgres import _decodificar

MENSAGEM = 'FATAL:  autenticação do tipo senha falhou para o usuário "guardiao_leitura"'


def test_erro_do_windows_em_portugues_sai_com_acentos():
    assert _decodificar((MENSAGEM + "\r\n").encode("cp1252")) == MENSAGEM + "\n"


def test_utf8_continua_igual():
    assert _decodificar(MENSAGEM.encode("utf-8")) == MENSAGEM
