"""Servidor local do Cofre (demo): API para o agente e painel para o dono.

Agente (token por agente, em variável de ambiente COFRE_TOKEN_AGENTE_<NOME>):
    POST /v1/tarefas   {"agente", "descricao", "cliente_id"}
    POST /v1/chamadas  {"tarefa", "ferramenta", "argumentos", "aprovacao_id"?}
Dono (token do painel + cookie assinado + CSRF):
    GET/POST /painel/login, GET /painel, POST /painel/sair
    POST /painel/aprovacoes/{id}/{aprovar|negar}
    POST /painel/emergencia/{ligar|desligar}, POST /painel/somente-leitura/{ligar|desligar}

As ferramentas do servidor são as FALSAS da Loja Demo. Variáveis: ver .env.example.
"""

from __future__ import annotations

import hashlib
import hmac
import json
import os
import secrets
import time
from collections import deque
from collections.abc import Callable
from dataclasses import dataclass
from datetime import UTC, datetime
from html import escape
from pathlib import Path
from typing import Any

from fastapi import FastAPI, Form, Header, HTTPException, Request
from fastapi.responses import HTMLResponse, JSONResponse, RedirectResponse
from pydantic import BaseModel, ConfigDict, Field

from cofre import politica as pol
from cofre.config import POLITICA_DEMO
from cofre.cripto import Chaves
from cofre.gateway import EMERGENCIA, SOMENTE_LEITURA, Cofre
from cofre.loja_demo import LojaDemo
from cofre.trilha import Banco

COOKIE = "cofre_sessao"
CABECALHOS = {
    "Content-Security-Policy": "default-src 'none'; style-src 'unsafe-inline'; form-action 'self'; frame-ancestors 'none'",
    "X-Frame-Options": "DENY",
    "X-Content-Type-Options": "nosniff",
    "Referrer-Policy": "no-referrer",
    "Cache-Control": "no-store",
}
TENTATIVAS_LOGIN = 5  # por janela de 60 s, por servidor


class ErroConfiguracao(Exception):
    pass


@dataclass
class ConfigServidor:
    db: Path
    chaves: Path
    politica: Path
    token_painel: str
    tokens_agentes: dict[str, str]

    @classmethod
    def do_ambiente(cls) -> ConfigServidor:
        token = os.environ.get("COFRE_TOKEN_PAINEL", "")
        if len(token) < 16:
            raise ErroConfiguracao("COFRE_TOKEN_PAINEL ausente ou com menos de 16 caracteres")
        agentes = {
            k.removeprefix("COFRE_TOKEN_AGENTE_").lower(): v for k, v in os.environ.items() if k.startswith("COFRE_TOKEN_AGENTE_")
        }
        if any(len(v) < 16 for v in agentes.values()):
            raise ErroConfiguracao("token de agente com menos de 16 caracteres")
        return cls(
            Path(os.environ.get("COFRE_DB", "reports/cofre-local.db")),
            Path(os.environ.get("COFRE_CHAVES", "reports/chaves")),
            Path(os.environ.get("COFRE_POLITICA", str(POLITICA_DEMO))),
            token,
            agentes,
        )


class PedidoTarefa(BaseModel):
    model_config = ConfigDict(extra="forbid")
    agente: str = Field(max_length=40)
    descricao: str = Field(max_length=2000)
    cliente_id: str | None = Field(default=None, max_length=40)


class PedidoChamada(BaseModel):
    model_config = ConfigDict(extra="forbid")
    tarefa: str = Field(max_length=20)
    ferramenta: str = Field(max_length=60)
    argumentos: dict[str, Any]
    aprovacao_id: int | None = None


def _assinar(segredo: str, valor: str) -> str:
    return hmac.new(segredo.encode(), valor.encode(), hashlib.sha256).hexdigest()


def criar_app(cfg: ConfigServidor, relogio: Callable[[], datetime] = lambda: datetime.now(UTC)) -> FastAPI:
    politica = pol.carregar(cfg.politica)  # política ruim: não sobe (falha fechada), antes de tocar no banco
    chaves = Chaves.carregar(cfg.chaves)
    cfg.db.parent.mkdir(parents=True, exist_ok=True)
    banco = Banco(cfg.db, chaves.assinatura, chaves.envelope.publica())
    banco.iniciar()
    cofre = Cofre(politica, banco, LojaDemo().ferramentas(), relogio)
    app = FastAPI(title="Cofre de Agentes (demo)", docs_url=None, redoc_url=None, openapi_url=None)
    app.state.cofre = cofre
    falhas: deque[float] = deque()

    # ------------------------------------------------------------------------------ agente

    def _agente(autorizacao: str | None) -> str:
        token = (autorizacao or "").removeprefix("Bearer ").strip()
        for nome, esperado in cfg.tokens_agentes.items():
            if token and hmac.compare_digest(token.encode(), esperado.encode()):
                return nome
        raise HTTPException(status_code=401, detail="token de agente inválido")

    @app.post("/v1/tarefas")
    def nova_tarefa(pedido: PedidoTarefa, authorization: str | None = Header(default=None)) -> dict[str, str]:
        agente = _agente(authorization)
        if pedido.agente != agente:
            raise HTTPException(status_code=403, detail="token não é deste agente")
        try:
            return {"tarefa": cofre.abrir_tarefa(agente, pedido.descricao, pedido.cliente_id)}
        except PermissionError as exc:
            raise HTTPException(status_code=403, detail=str(exc)) from exc

    @app.post("/v1/chamadas")
    def chamada(pedido: PedidoChamada, authorization: str | None = Header(default=None)) -> JSONResponse:
        agente = _agente(authorization)
        t = banco.tarefa(pedido.tarefa)
        if t is None or t["agente"] != agente:
            raise HTTPException(status_code=404, detail="tarefa não encontrada para este agente")
        r = cofre.chamar(pedido.tarefa, pedido.ferramenta, pedido.argumentos, pedido.aprovacao_id)
        corpo = {
            "decisao": r.decisao.value,
            "motivos": r.motivos,
            "evento": r.seq,
            "aprovacao_id": r.aprovacao_id,
            "resultado": json.loads(json.dumps(r.resultado, default=str)),
            "erro": r.erro,
        }
        return JSONResponse(corpo)

    # ------------------------------------------------------------------------------ painel

    def _sessao(request: Request) -> str:
        nonce, _, assinatura = request.cookies.get(COOKIE, "").partition(".")
        if not nonce or not hmac.compare_digest(_assinar(cfg.token_painel, nonce), assinatura):
            raise HTTPException(status_code=303, headers={"Location": "/painel/login"})
        return nonce

    def _csrf_ok(nonce: str, csrf: str) -> None:
        if not hmac.compare_digest(_assinar(cfg.token_painel, f"csrf:{nonce}"), csrf):
            raise HTTPException(status_code=403, detail="CSRF inválido")

    @app.get("/painel/login", response_class=HTMLResponse)
    def login_form() -> HTMLResponse:
        return HTMLResponse(
            "<!DOCTYPE html><html lang='pt-BR'><meta charset='utf-8'><title>Cofre — entrar</title>"
            "<form method='post'><label>Token do painel <input type='password' name='token'></label>"
            "<button>Entrar</button></form></html>",
            headers=CABECALHOS,
        )

    @app.post("/painel/login")
    def login(request: Request, token: str = Form(max_length=200)) -> RedirectResponse:
        agora = time.monotonic()
        while falhas and agora - falhas[0] > 60:
            falhas.popleft()
        if len(falhas) >= TENTATIVAS_LOGIN:
            raise HTTPException(status_code=429, detail="muitas tentativas; espere um minuto")
        if not hmac.compare_digest(token.encode(), cfg.token_painel.encode()):
            falhas.append(agora)
            banco.registrar(relogio(), "login_recusado", motivos=["token errado"])
            raise HTTPException(status_code=401, detail="token inválido")
        nonce = secrets.token_hex(16)
        r = RedirectResponse("/painel", status_code=303)
        r.set_cookie(
            COOKIE,
            f"{nonce}.{_assinar(cfg.token_painel, nonce)}",
            httponly=True,
            samesite="strict",
            secure=request.url.scheme == "https",
            max_age=4 * 3600,
        )
        banco.registrar(relogio(), "login")
        return r

    @app.post("/painel/sair")
    def sair() -> RedirectResponse:
        r = RedirectResponse("/painel/login", status_code=303)
        r.delete_cookie(COOKIE)
        return r

    @app.get("/painel", response_class=HTMLResponse)
    def painel(request: Request) -> HTMLResponse:
        nonce = _sessao(request)
        csrf = escape(_assinar(cfg.token_painel, f"csrf:{nonce}"))

        def botao(acao: str, rotulo: str) -> str:
            return (
                f"<form method='post' action='{acao}'><input type='hidden' name='csrf' value='{csrf}'>"
                f"<button>{escape(rotulo)}</button></form>"
            )

        linhas_pend = []
        for a in banco.aprovacoes("pendente"):
            base = f"/painel/aprovacoes/{a['id']}"
            linhas_pend.append(
                f"<tr><td>#{a['id']}</td><td>{escape(a['tarefa'])}</td><td>{escape(a['ferramenta'])}</td>"
                f"<td>{escape(a['argumentos'])}</td><td>{escape(a['motivo'])}</td><td>"
                f"{botao(base + '/aprovar', 'Aprovar')} {botao(base + '/negar', 'Negar')}</td></tr>"
            )
        pend = "".join(linhas_pend)
        eventos = "".join(
            f"<tr><td>{e['seq']}</td><td>{escape(e['tipo'])}</td><td>{escape(e['ferramenta'] or '')}</td>"
            f"<td>{escape(e['decisao'] or '')}</td><td>{escape('; '.join(json.loads(e['motivos'])))}</td></tr>"
            for e in banco.eventos(50)
        )
        emerg, leitura = banco.estado(EMERGENCIA), banco.estado(SOMENTE_LEITURA)
        html = (
            "<!DOCTYPE html><html lang='pt-BR'><meta charset='utf-8'><title>Cofre — painel (demo)</title>"
            "<h1>Cofre de Agentes — painel ao vivo (demo, dados fictícios)</h1>"
            f"<p>Desligamento de emergência: <b>{'LIGADO' if emerg else 'desligado'}</b> "
            f"{botao('/painel/emergencia/' + ('desligar' if emerg else 'ligar'), 'Desligar' if emerg else 'Ligar')}</p>"
            f"<p>Somente leitura: <b>{'LIGADO' if leitura else 'desligado'}</b> "
            f"{botao('/painel/somente-leitura/' + ('desligar' if leitura else 'ligar'), 'Desligar' if leitura else 'Ligar')}"
            "</p><h2>Aprovações pendentes</h2><table border=1><tr><th>#</th><th>Tarefa</th><th>Ferramenta</th>"
            f"<th>Argumentos</th><th>Por quê</th><th></th></tr>{pend or '<tr><td colspan=6>Nenhuma.</td></tr>'}</table>"
            f"<h2>Últimos eventos</h2><table border=1>{eventos}</table>{botao('/painel/sair', 'Sair')}</html>"
        )
        return HTMLResponse(html, headers=CABECALHOS)

    @app.post("/painel/aprovacoes/{aid}/{decisao}")
    def decidir(request: Request, aid: int, decisao: str, csrf: str = Form("")) -> RedirectResponse:
        _csrf_ok(_sessao(request), csrf)
        if decisao not in ("aprovar", "negar"):
            raise HTTPException(status_code=404)
        if not cofre.decidir(aid, decisao == "aprovar", "dono (painel)"):
            raise HTTPException(status_code=409, detail="aprovação não está pendente ou já venceu")
        return RedirectResponse("/painel", status_code=303)

    @app.post("/painel/{controle}/{acao}")
    def controle(request: Request, controle: str, acao: str, csrf: str = Form("")) -> RedirectResponse:
        _csrf_ok(_sessao(request), csrf)
        if acao not in ("ligar", "desligar"):
            raise HTTPException(status_code=404)
        funcoes = {"emergencia": cofre.emergencia, "somente-leitura": cofre.somente_leitura}
        if controle not in funcoes:
            raise HTTPException(status_code=404)
        funcoes[controle](acao == "ligar", "dono (painel)", "pelo painel")
        return RedirectResponse("/painel", status_code=303)

    return app
