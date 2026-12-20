"""Política de permissão mínima, em TOML. Negar por padrão; arquivo inválido não carrega (falha fechada)."""

from __future__ import annotations

import tomllib
from decimal import Decimal
from enum import StrEnum
from pathlib import Path

from pydantic import BaseModel, ConfigDict, Field, ValidationError, model_validator


class ErroPolitica(Exception):
    """Política malformada. O Cofre não sobe com política que não entende."""


class Classe(StrEnum):
    LEITURA = "leitura"
    ESCRITA = "escrita"
    SENSIVEL = "sensivel"
    IRREVERSIVEL = "irreversivel"


class Limite(BaseModel):
    model_config = ConfigDict(extra="forbid")
    max: Decimal = Field(ge=0)
    max_com_aprovacao: Decimal | None = Field(default=None, ge=0)

    @model_validator(mode="after")
    def _coerente(self) -> Limite:
        if self.max_com_aprovacao is not None and self.max_com_aprovacao < self.max:
            raise ValueError("max_com_aprovacao não pode ser menor que max")
        return self


class PoliticaFerramenta(BaseModel):
    model_config = ConfigDict(extra="forbid")
    classe: Classe
    descricao: str = ""
    argumentos: list[str] = Field(default_factory=list)  # exatamente estes; argumento extra é negado
    proibida: bool = False
    motivo: str = ""
    escopo_cliente: bool = False  # argumento cliente_id tem de ser o cliente da tarefa
    limites: dict[str, Limite] = Field(default_factory=dict)
    saida: bool = False  # manda dado para fora: passa pelo DLP
    destinos_permitidos: list[str] = Field(default_factory=list)  # sufixos de destino que não exigem aprovação

    @model_validator(mode="after")
    def _coerente(self) -> PoliticaFerramenta:
        faltando = set(self.limites) - set(self.argumentos)
        if faltando:
            raise ValueError(f"limite para argumento não declarado: {sorted(faltando)}")
        if self.escopo_cliente and "cliente_id" not in self.argumentos:
            raise ValueError("escopo_cliente exige o argumento cliente_id")
        if self.saida and self.classe == Classe.LEITURA:
            raise ValueError("ferramenta de saída não pode ser classe leitura")
        if self.proibida and not self.motivo:
            raise ValueError("ferramenta proibida precisa de motivo")
        return self


class Orcamento(BaseModel):
    model_config = ConfigDict(extra="forbid")
    max_tokens: int = Field(gt=0)
    max_usd: Decimal = Field(gt=0)
    max_chamadas: int = Field(gt=0)


class PoliticaAgente(BaseModel):
    model_config = ConfigDict(extra="forbid")
    descricao: str
    modelo: str
    orcamento: Orcamento
    aprovacao_minutos: int = Field(default=15, gt=0, le=24 * 60)
    ferramentas: dict[str, PoliticaFerramenta]


class Politica(BaseModel):
    model_config = ConfigDict(extra="forbid")
    versao: int = Field(ge=1)
    nome: str
    agente: dict[str, PoliticaAgente]

    def ferramenta(self, agente: str, nome: str) -> PoliticaFerramenta | None:
        a = self.agente.get(agente)
        return None if a is None else a.ferramentas.get(nome)


def carregar(caminho: Path) -> Politica:
    try:
        dados = tomllib.loads(caminho.read_text(encoding="utf-8"))
        return Politica.model_validate(dados)
    except (OSError, tomllib.TOMLDecodeError, ValidationError) as exc:
        raise ErroPolitica(f"política inválida em {caminho}: {exc}") from exc
