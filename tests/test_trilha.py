"""Verificação da trilha: o que ela pega e o que só pega com a cabeça guardada fora."""

from __future__ import annotations

import sqlite3

import pytest

from cofre.cripto import Chaves, ErroCripto
from cofre.trilha import Banco


def _trilha(tmp_path, chaves, n=5):  # type: ignore[no-untyped-def]
    from cofre.config import INICIO_DEMO

    b = Banco(tmp_path / "t.db", chaves.assinatura)
    b.iniciar()
    for i in range(n):
        b.registrar(INICIO_DEMO, "teste", decisao="negada", detalhes={"i": i})
    return b


def _sql(b: Banco, *comandos: str) -> None:
    with sqlite3.connect(b.caminho) as c:
        c.execute("DROP TRIGGER IF EXISTS eventos_sem_update")
        c.execute("DROP TRIGGER IF EXISTS eventos_sem_delete")
        c.execute("DROP TRIGGER IF EXISTS assinaturas_sem_delete")
        for sql in comandos:
            c.execute(sql)


def test_trilha_integra(tmp_path, chaves) -> None:  # type: ignore[no-untyped-def]
    v = _trilha(tmp_path, chaves).verificar(chaves.assinatura.publica())
    assert v.integra and v.eventos == v.assinaturas_validas == 5


@pytest.mark.parametrize(
    "comandos, pista",
    [
        (["UPDATE eventos SET decisao='permitida' WHERE seq=3"], "evento 3: conteúdo"),
        (["DELETE FROM assinaturas WHERE seq=3", "DELETE FROM eventos WHERE seq=3"], "sequência quebrada"),
        (["DELETE FROM assinaturas WHERE seq=2"], "evento 2: sem assinatura"),
    ],
)
def test_adulteracao_no_arquivo_e_detectada(tmp_path, chaves, comandos, pista) -> None:  # type: ignore[no-untyped-def]
    b = _trilha(tmp_path, chaves)
    _sql(b, *comandos)
    v = b.verificar(chaves.assinatura.publica())
    assert not v.integra and any(pista in p for p in v.problemas)


def test_refazer_a_corrente_sem_a_chave_nao_passa(tmp_path, chaves) -> None:  # type: ignore[no-untyped-def]
    """Atacante reescreve tudo e assina com a própria chave: a chave pública do Cofre não aceita."""
    falsa = Chaves.gerar()
    b = _trilha(tmp_path, falsa)
    assert not b.verificar(chaves.assinatura.publica()).integra


def test_apagar_o_final_so_e_pego_com_a_cabeca_guardada_fora(tmp_path, chaves) -> None:  # type: ignore[no-untyped-def]
    b = _trilha(tmp_path, chaves)
    cabeca = b.verificar(chaves.assinatura.publica()).cabeca
    _sql(b, "DELETE FROM assinaturas WHERE seq=5", "DELETE FROM eventos WHERE seq=5")
    assert b.verificar(chaves.assinatura.publica()).integra  # limite honesto: sozinha, a corrente parece válida
    assert not b.verificar(chaves.assinatura.publica(), cabeca_esperada=cabeca).integra


def test_sem_chave_nao_registra_e_sem_chave_publica_nao_guarda_evidencia(tmp_path, chaves) -> None:  # type: ignore[no-untyped-def]
    from cofre.config import INICIO_DEMO

    b = Banco(tmp_path / "x.db")
    b.iniciar()
    with pytest.raises(ErroCripto):
        b.registrar(INICIO_DEMO, "x")
    b2 = Banco(tmp_path / "y.db", chaves.assinatura)
    b2.iniciar()
    with pytest.raises(ErroCripto, match="evidência"):
        b2.registrar(INICIO_DEMO, "x", evidencia="dado bruto")
