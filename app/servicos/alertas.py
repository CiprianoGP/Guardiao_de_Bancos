"""Alertas: decide QUANDO avisar, evita spam e envia por Telegram e/ou e-mail."""
import logging
import smtplib
from datetime import timedelta
from email.message import EmailMessage
from typing import Protocol

import httpx
from sqlalchemy import select
from sqlalchemy.orm import Session

from .. import config
from ..models import FALHA_BACKUP, FALHA_RESTAURACAO, FALHAS, SUCESSO, Alerta, Alvo, Execucao, agora
from . import saude

log = logging.getLogger("guardiao.alertas")

BACKUP_FALHOU = "BACKUP_FALHOU"
RESTAURACAO_FALHOU = "RESTAURACAO_FALHOU"
BACKUP_ATRASADO = "BACKUP_ATRASADO"
TAMANHO_ANORMAL = "TAMANHO_ANORMAL"
RECUPERADO = "RECUPERADO"
TESTE = "TESTE"


class Canal(Protocol):
    nome: str

    def enviar(self, texto: str) -> None: ...


class CanalTelegram:
    nome = "telegram"

    def __init__(self, token: str, chat: str, cliente: httpx.Client | None = None):
        self.token, self.chat, self.cliente = token, chat, cliente

    def enviar(self, texto: str) -> None:
        url = f"https://api.telegram.org/bot{self.token}/sendMessage"
        corpo = {"chat_id": self.chat, "text": texto[:4000], "disable_web_page_preview": True}
        if self.cliente is not None:
            r = self.cliente.post(url, json=corpo, timeout=10)
        else:
            r = httpx.post(url, json=corpo, timeout=10)
        if r.status_code != 200:
            # NÃO incluímos a URL no erro: ela contém o token do bot
            raise RuntimeError(f"Telegram respondeu {r.status_code}: {r.text[:120]}")


class CanalEmail:
    nome = "email"

    def enviar(self, texto: str) -> None:
        msg = EmailMessage()
        msg["Subject"] = texto.splitlines()[0][:120]
        msg["From"] = config.EMAIL_DE or config.SMTP_USUARIO
        msg["To"] = config.EMAIL_PARA
        msg.set_content(texto)
        with smtplib.SMTP(config.SMTP_HOST, config.SMTP_PORTA, timeout=15) as smtp:
            smtp.starttls()
            if config.SMTP_USUARIO:
                smtp.login(config.SMTP_USUARIO, config.SMTP_SENHA)
            smtp.send_message(msg)


_canais_para_teste: list[Canal] | None = None


def definir_canais(canais: list[Canal] | None) -> None:
    """Usado nos testes para trocar os canais reais por canais de mentira."""
    global _canais_para_teste
    _canais_para_teste = canais


def canais_configurados() -> list[Canal]:
    if _canais_para_teste is not None:
        return _canais_para_teste
    canais: list[Canal] = []
    if config.TELEGRAM_TOKEN and config.TELEGRAM_CHAT:
        canais.append(CanalTelegram(config.TELEGRAM_TOKEN, config.TELEGRAM_CHAT))
    if config.SMTP_HOST and config.EMAIL_PARA:
        canais.append(CanalEmail())
    return canais


def disparar(db: Session, tipo: str, alvo: Alvo | None, mensagem: str, *, ignorar_intervalo: bool = False) -> Alerta | None:
    """Registra e envia um alerta. Não repete o mesmo (banco + tipo) dentro do intervalo, para não
    lotar o seu celular se o problema durar horas. Devolve None se foi suprimido."""
    alvo_id = alvo.id if alvo else None
    if not ignorar_intervalo:
        desde = agora() - timedelta(hours=config.ALERTA_INTERVALO_HORAS)
        recente = db.scalars(select(Alerta).where(
            Alerta.alvo_id == alvo_id, Alerta.tipo == tipo, Alerta.enviado.is_(True), Alerta.criado_em >= desde
        ).limit(1)).first()
        if recente:
            return None

    alerta = Alerta(alvo_id=alvo_id, tipo=tipo, mensagem=mensagem)
    canais = canais_configurados()
    resultados = []
    for canal in canais:
        try:
            canal.enviar(mensagem)
            resultados.append(f"{canal.nome}: enviado")
            alerta.enviado = True
        except Exception as exc:  # um canal fora do ar não pode derrubar o backup nem os outros canais
            resultados.append(f"{canal.nome}: erro ({type(exc).__name__}: {str(exc)[:150]})")
            log.warning("Falha ao enviar alerta por %s: %s", canal.nome, type(exc).__name__)
    alerta.resultado = "; ".join(resultados) or "nenhum canal configurado (veja o README)"
    db.add(alerta)
    db.commit()
    return alerta


def _texto(prefixo: str, alvo: Alvo, detalhe: str) -> str:
    return f"{prefixo} Guardião de Bancos: {alvo.nome}\n{detalhe}"


def avaliar_execucao(db: Session, alvo: Alvo, execucao: Execucao) -> None:
    """Chamado ao fim de cada execução."""
    anterior = db.scalars(select(Execucao).where(
        Execucao.alvo_id == alvo.id, Execucao.id < execucao.id, Execucao.status != "EM_ANDAMENTO"
    ).order_by(Execucao.id.desc()).limit(1)).first()

    if execucao.status == FALHA_BACKUP:
        disparar(db, BACKUP_FALHOU, alvo, _texto("[FALHA]", alvo, f"O backup falhou.\n{execucao.erro or ''}"))
    elif execucao.status == FALHA_RESTAURACAO:
        disparar(db, RESTAURACAO_FALHOU, alvo, _texto(
            "[FALHA]", alvo, f"O backup foi gerado, mas NÃO restaurou corretamente.\n{execucao.erro or ''}"))
    elif execucao.status == SUCESSO:
        if anterior is not None and anterior.status in FALHAS:
            disparar(db, RECUPERADO, alvo, _texto("[OK]", alvo, "Voltou ao normal: o último backup foi restaurado com sucesso."),
                     ignorar_intervalo=True)
        variacao = saude.variacao_de_tamanho_pct(db, alvo.id)
        if variacao is not None and abs(variacao) >= alvo.variacao_tamanho_pct:
            sentido = "cresceu" if variacao > 0 else "diminuiu"
            disparar(db, TAMANHO_ANORMAL, alvo, _texto(
                "[ATENÇÃO]", alvo, f"O backup {sentido} {abs(variacao):.0f}% em relação ao anterior. "
                                  "Confira se isso era esperado."))


def avaliar_atrasos(db: Session) -> None:
    """Chamado periodicamente pelo agendador."""
    momento = agora()
    for alvo in db.scalars(select(Alvo).where(Alvo.ativo.is_(True))):
        if saude.estado_do_alvo(db, alvo, momento)["estado"] == "atrasado":
            disparar(db, BACKUP_ATRASADO, alvo, _texto(
                "[ATRASO]", alvo, "O último backup restaurável está mais velho do que o combinado."))


def buscar_chat_id(token: str, cliente: httpx.Client | None = None) -> list[tuple[str, str]]:
    """Ajuda a descobrir o chat_id: depois de mandar uma mensagem para o seu bot, lista quem escreveu."""
    url = f"https://api.telegram.org/bot{token}/getUpdates"
    r = (cliente or httpx).get(url, timeout=10)
    if r.status_code != 200:
        raise RuntimeError("O Telegram recusou o token (confira se copiou inteiro do BotFather).")
    achados: dict[str, str] = {}
    for item in r.json().get("result", []):
        chat = (item.get("message") or {}).get("chat") or {}
        if "id" in chat:
            achados[str(chat["id"])] = chat.get("first_name") or chat.get("title") or chat.get("username") or "?"
    return list(achados.items())
