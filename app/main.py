"""Ponto de entrada: API em /api e o painel (frontend/) servido na raiz, tudo na mesma porta."""
import logging
import mimetypes
from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from fastapi.staticfiles import StaticFiles

from . import config
from .db import SessaoLocal, criar_tabelas
from .errors import ErroNegocio
from .routes import alvos, auth, sistema
from .servicos import agendador as modulo_agendador
from .servicos import backup

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
log = logging.getLogger("guardiao")

# Em alguns Windows o registro diz que .js é "text/plain" e o navegador recusa módulos ES.
mimetypes.add_type("text/javascript", ".js")

FRONTEND = Path(__file__).resolve().parent.parent / "frontend"


@asynccontextmanager
async def ciclo_de_vida(app: FastAPI):
    criar_tabelas()
    with SessaoLocal() as db:
        interrompidas = backup.marcar_interrompidas(db)
        if interrompidas:
            log.warning("%d execução(ões) estavam 'em andamento' e foram marcadas como interrompidas.", interrompidas)
    config.segredo_jwt()   # gera os segredos já na partida, em vez de na primeira requisição
    config.chave_cifra()
    ag = None
    if config.AGENDADOR_ATIVO:
        ag = modulo_agendador.Agendador()
        ag.start()
    yield
    if ag:
        ag.parar()


app = FastAPI(title="Guardião de Bancos", version="1.0.0", lifespan=ciclo_de_vida,
              docs_url="/api/docs", openapi_url="/api/openapi.json", redoc_url=None)


@app.exception_handler(ErroNegocio)
async def tratar_erro_negocio(_req: Request, exc: ErroNegocio):
    return JSONResponse(status_code=exc.status, content={"detail": exc.mensagem, **exc.extras})


@app.exception_handler(RequestValidationError)
async def tratar_validacao(_req: Request, exc: RequestValidationError):
    primeiro = exc.errors()[0] if exc.errors() else {}
    mensagem = str(primeiro.get("msg", "Dados inválidos.")).removeprefix("Value error, ")
    campo = ".".join(str(p) for p in primeiro.get("loc", []) if p not in ("body", "query", "path"))
    return JSONResponse(status_code=422, content={"detail": f"{campo}: {mensagem}" if campo else mensagem})


@app.middleware("http")
async def cabecalhos_de_seguranca(request: Request, call_next):
    resposta = await call_next(request)
    resposta.headers["X-Content-Type-Options"] = "nosniff"
    resposta.headers["X-Frame-Options"] = "DENY"
    resposta.headers["Referrer-Policy"] = "no-referrer"
    if request.url.path.startswith("/api"):
        resposta.headers["Cache-Control"] = "no-store"   # nada de resposta da API guardada em cache
    return resposta


for roteador in (auth.router, alvos.router, sistema.router):
    app.include_router(roteador, prefix="/api")

if FRONTEND.is_dir():
    app.mount("/", StaticFiles(directory=FRONTEND, html=True), name="painel")
