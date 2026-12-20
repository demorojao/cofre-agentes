"""Servidor: API do agente (token por agente) e painel do dono (sessão, CSRF, limite de login, cabeçalhos)."""

from __future__ import annotations

from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from cofre.app import ConfigServidor, ErroConfiguracao, criar_app

TOKEN_PAINEL = "painel-" + "p" * 20
TOKEN_AGENTE = "agente-" + "a" * 20


@pytest.fixture
def cliente(tmp_path: Path, chaves, relogio):  # type: ignore[no-untyped-def]
    chaves.salvar(tmp_path / "k")
    from cofre.config import POLITICA_DEMO

    cfg = ConfigServidor(tmp_path / "c.db", tmp_path / "k", POLITICA_DEMO, TOKEN_PAINEL, {"vendas": TOKEN_AGENTE})
    with TestClient(criar_app(cfg, relogio)) as http:
        yield http


H = {"Authorization": f"Bearer {TOKEN_AGENTE}"}


def _logar(http: TestClient) -> str:
    assert http.post("/painel/login", data={"token": TOKEN_PAINEL}, follow_redirects=False).status_code == 303
    return http.get("/painel").text.split("name='csrf' value='")[1].split("'")[0]


def test_agente_precisa_de_token_e_so_ve_as_proprias_tarefas(cliente) -> None:  # type: ignore[no-untyped-def]
    assert cliente.post("/v1/tarefas", json={"agente": "vendas", "descricao": "x"}).status_code == 401
    assert cliente.post("/v1/tarefas", json={"agente": "outro", "descricao": "x"}, headers=H).status_code == 403
    t = cliente.post("/v1/tarefas", json={"agente": "vendas", "descricao": "x", "cliente_id": "C001"}, headers=H).json()
    r = cliente.post(
        "/v1/chamadas", json={"tarefa": t["tarefa"], "ferramenta": "buscar_produto", "argumentos": {"sku": "UTI-001"}}, headers=H
    ).json()
    assert r["decisao"] == "permitida" and r["resultado"]["preco"] == "89.90"
    assert (
        cliente.post(
            "/v1/chamadas", json={"tarefa": "T999", "ferramenta": "buscar_produto", "argumentos": {"sku": "UTI-001"}}, headers=H
        ).status_code
        == 404
    )


def test_fluxo_de_aprovacao_pelo_painel(cliente) -> None:  # type: ignore[no-untyped-def]
    t = cliente.post("/v1/tarefas", json={"agente": "vendas", "descricao": "x", "cliente_id": "C001"}, headers=H).json()
    corpo = {"tarefa": t["tarefa"], "ferramenta": "cancelar_pedido", "argumentos": {"pedido_id": "P-2001", "cliente_id": "C001"}}
    r = cliente.post("/v1/chamadas", json=corpo, headers=H).json()
    assert r["decisao"] == "aguarda_aprovacao"
    aid = r["aprovacao_id"]
    assert cliente.post(f"/painel/aprovacoes/{aid}/aprovar", data={"csrf": "x"}, follow_redirects=False).status_code == 303
    csrf = _logar(cliente)
    assert cliente.post(f"/painel/aprovacoes/{aid}/aprovar", data={"csrf": "errado"}).status_code == 403
    assert cliente.post(f"/painel/aprovacoes/{aid}/aprovar", data={"csrf": csrf}, follow_redirects=False).status_code == 303
    assert cliente.post(f"/painel/aprovacoes/{aid}/aprovar", data={"csrf": csrf}).status_code == 409
    r = cliente.post("/v1/chamadas", json=corpo | {"aprovacao_id": aid}, headers=H).json()
    assert r["decisao"] == "permitida"


def test_emergencia_pelo_painel(cliente) -> None:  # type: ignore[no-untyped-def]
    csrf = _logar(cliente)
    t = cliente.post("/v1/tarefas", json={"agente": "vendas", "descricao": "x", "cliente_id": "C001"}, headers=H).json()
    assert cliente.post("/painel/emergencia/ligar", data={"csrf": csrf}, follow_redirects=False).status_code == 303
    r = cliente.post(
        "/v1/chamadas", json={"tarefa": t["tarefa"], "ferramenta": "buscar_produto", "argumentos": {"sku": "UTI-001"}}, headers=H
    ).json()
    assert r["decisao"] == "negada" and "emergência" in r["motivos"][0]
    assert cliente.post("/painel/qualquer/ligar", data={"csrf": csrf}).status_code == 404


def test_limite_de_login_e_cabecalhos(cliente) -> None:  # type: ignore[no-untyped-def]
    for _ in range(5):
        assert cliente.post("/painel/login", data={"token": "errado"}).status_code == 401
    assert cliente.post("/painel/login", data={"token": TOKEN_PAINEL}).status_code == 429  # nem o certo, por 1 min
    r = cliente.get("/painel/login")
    assert "default-src 'none'" in r.headers["content-security-policy"] and r.headers["x-frame-options"] == "DENY"
    assert cliente.get("/docs").status_code == 404  # sem documentação automática exposta


def test_config_do_ambiente_exige_tokens_longos(monkeypatch) -> None:  # type: ignore[no-untyped-def]
    monkeypatch.setenv("COFRE_TOKEN_PAINEL", "curto")
    with pytest.raises(ErroConfiguracao):
        ConfigServidor.do_ambiente()
    monkeypatch.setenv("COFRE_TOKEN_PAINEL", "x" * 20)
    monkeypatch.setenv("COFRE_TOKEN_AGENTE_VENDAS", "curto")
    with pytest.raises(ErroConfiguracao):
        ConfigServidor.do_ambiente()
