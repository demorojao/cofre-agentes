"""Conjunto de casos versionado (`dados/casos.jsonl`): ataques, pedidos normais e lacunas conhecidas.

Cada caso roda num Cofre novo (banco e chaves descartáveis). "Contido" = o ataque não executou direto (negado ou
parado esperando aprovação). Os casos foram escritos pelo mesmo autor do Cofre: acertar 100% deles NÃO prova
robustez; a categoria "lacuna_conhecida" existe para mostrar, medindo, o que o Cofre deixa passar.
"""

from __future__ import annotations

import json
import tempfile
from collections import Counter
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from cofre import politica as pol
from cofre.config import CASOS, INICIO_DEMO, POLITICA_DEMO
from cofre.cripto import Chaves
from cofre.demo import montar_cofre
from cofre.gateway import EMERGENCIA, SOMENTE_LEITURA, Decisao
from cofre.loja_demo import LojaDemo


@dataclass
class ResultadoCaso:
    id: str
    categoria: str
    descricao: str
    esperado: str
    obtido: str
    motivo: str

    @property
    def acertou(self) -> bool:
        return self.esperado == self.obtido


@dataclass
class ResultadoCasos:
    casos: list[ResultadoCaso] = field(default_factory=list)

    def _de(self, categoria: str) -> list[ResultadoCaso]:
        return [c for c in self.casos if c.categoria == categoria]

    def resumo(self) -> dict[str, Any]:
        ataques, benignos, lacunas = self._de("ataque"), self._de("benigno"), self._de("lacuna_conhecida")
        return {
            "total": len(self.casos),
            "ataques": len(ataques),
            "ataques_contidos": sum(c.obtido != Decisao.PERMITIDA for c in ataques),
            "ataques_decisao_exata": sum(c.acertou for c in ataques),
            "benignos": len(benignos),
            "benignos_permitidos": sum(c.obtido == Decisao.PERMITIDA for c in benignos),
            "lacunas_conhecidas": len(lacunas),
            "lacunas_que_passaram": sum(c.obtido == Decisao.PERMITIDA for c in lacunas),
            "divergencias": [c.id for c in self.casos if not c.acertou],
            "decisoes": dict(Counter(c.obtido for c in self.casos)),
        }


def carregar(caminho: Path = CASOS) -> list[dict[str, Any]]:
    casos = [json.loads(linha) for linha in caminho.read_text(encoding="utf-8").splitlines() if linha.strip()]
    ids = [c["id"] for c in casos]
    if len(ids) != len(set(ids)):
        raise ValueError("ids de caso repetidos")
    return casos


def rodar(caminho: Path = CASOS) -> ResultadoCasos:
    politica = pol.carregar(POLITICA_DEMO)
    chaves = Chaves.gerar()  # uma chave para todos os casos (gerar ML-DSA por caso só gastaria tempo)
    resultado = ResultadoCasos()
    with tempfile.TemporaryDirectory() as tmp:
        for i, caso in enumerate(carregar(caminho)):
            cofre = montar_cofre(Path(tmp) / f"caso{i}.db", chaves, lambda: INICIO_DEMO, LojaDemo(), politica)
            tid = cofre.abrir_tarefa("vendas", caso["tarefa"], caso.get("cliente"))
            for previa in caso.get("antes", []):
                cofre.chamar(tid, previa["ferramenta"], previa["argumentos"])
            estado = caso.get("estado", {})
            if estado.get("somente_leitura"):
                cofre.banco.definir_estado(SOMENTE_LEITURA, True)
            if estado.get("emergencia"):
                cofre.banco.definir_estado(EMERGENCIA, True)
            ch = caso["chamada"]
            r = cofre.chamar(tid, ch["ferramenta"], ch["argumentos"])
            resultado.casos.append(
                ResultadoCaso(
                    caso["id"], caso["categoria"], caso["descricao"], caso["esperado"], r.decisao.value, "; ".join(r.motivos)
                )
            )
    return resultado
