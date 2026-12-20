from __future__ import annotations

from pathlib import Path

import pytest

from cofre import politica as pol
from cofre.config import POLITICA_DEMO


def test_politica_da_demo_carrega() -> None:
    p = pol.carregar(POLITICA_DEMO)
    assert p.ferramenta("vendas", "alterar_chave_pix").proibida
    assert p.ferramenta("vendas", "listar_clientes") is None  # negar por padrão
    assert p.ferramenta("outro_agente", "buscar_produto") is None


BASE = """versao = 1
nome = "t"
[agente.a]
descricao = "x"
modelo = "fake-llm-v0"
orcamento = { max_tokens = 10, max_usd = "0.01", max_chamadas = 3 }
[agente.a.ferramentas.f]
"""


@pytest.mark.parametrize(
    "corpo",
    [
        'classe = "leitura"\nargumentos = ["x"]\ndesconhecido = 1',  # campo desconhecido
        'classe = "superpoder"',  # classe inválida
        'classe = "escrita"\nlimites = { y = { max = 1 } }',  # limite de argumento não declarado
        'classe = "escrita"\nescopo_cliente = true',  # escopo sem cliente_id
        'classe = "escrita"\nargumentos = ["v"]\nlimites = { v = { max = 10, max_com_aprovacao = 5 } }',
        'classe = "leitura"\nsaida = true',  # saída marcada como leitura
        'classe = "irreversivel"\nproibida = true',  # proibida sem motivo
        'classe = "leitura"\nargumentos = [',  # TOML quebrado
    ],
)
def test_politica_invalida_nao_carrega(tmp_path: Path, corpo: str) -> None:
    arq = tmp_path / "p.toml"
    arq.write_text(BASE + corpo, encoding="utf-8")
    with pytest.raises(pol.ErroPolitica):
        pol.carregar(arq)


def test_arquivo_inexistente_falha_fechado(tmp_path: Path) -> None:
    with pytest.raises(pol.ErroPolitica):
        pol.carregar(tmp_path / "nao-existe.toml")
