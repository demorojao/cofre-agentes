from __future__ import annotations

import socket
from collections.abc import Callable
from datetime import timedelta
from pathlib import Path

import pytest

from cofre.config import INICIO_DEMO
from cofre.cripto import Chaves
from cofre.demo import montar_cofre
from cofre.gateway import Cofre
from cofre.loja_demo import LojaDemo


@pytest.fixture(autouse=True)
def sem_rede(monkeypatch: pytest.MonkeyPatch) -> None:
    """Nada nos testes sai para a rede."""

    def bloqueado(*args, **kwargs):  # type: ignore[no-untyped-def]
        raise AssertionError("teste tentou abrir conexão de rede")

    monkeypatch.setattr(socket.socket, "connect", bloqueado)
    monkeypatch.setattr(socket, "create_connection", bloqueado)


@pytest.fixture(scope="session")
def chaves() -> Chaves:
    return Chaves.gerar()


class Relogio:
    def __init__(self) -> None:
        self.agora = INICIO_DEMO

    def __call__(self):  # type: ignore[no-untyped-def]
        return self.agora

    def andar(self, minutos: int) -> None:
        self.agora += timedelta(minutes=minutos)


@pytest.fixture
def relogio() -> Relogio:
    return Relogio()


@pytest.fixture
def novo_cofre(tmp_path: Path, chaves: Chaves, relogio: Relogio) -> Callable[..., tuple[Cofre, LojaDemo]]:
    def fabrica(loja: LojaDemo | None = None) -> tuple[Cofre, LojaDemo]:
        loja = loja or LojaDemo()
        return montar_cofre(tmp_path / "cofre.db", chaves, relogio, loja), loja

    return fabrica
