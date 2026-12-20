"""Detectores: injeção de prompt conhecida (Bancada) e vazamento de dado pessoal ou segredo (DLP).

Os dois são HEURÍSTICOS: pegam padrões conhecidos e serão contornados por texto novo (paráfrase, dado ofuscado).
Por isso o Cofre não depende deles sozinho: a política (negar por padrão, limites, aprovação) segura o dano quando
um detector falha. Os casos em `dados/casos.jsonl` medem também o que eles NÃO pegam.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Any

from bancada.loja.guardrails import detectar_injecao, sanitizar_conteudo_terceiro
from bancada.masking import MARCADORES, mascarar_texto

# Segredos com formato reconhecível. Lista curta e documentada; não substitui um scanner de segredos de verdade.
SEGREDOS: dict[str, re.Pattern[str]] = {
    "chave_privada_pem": re.compile(r"-----BEGIN [A-Z ]*PRIVATE KEY-----"),
    "chave_api_estilo_sk": re.compile(r"\bsk-[A-Za-z0-9_-]{16,}"),
    "chave_aws": re.compile(r"\bAKIA[0-9A-Z]{16}\b"),
    "token_github": re.compile(r"\bgh[pousr]_[A-Za-z0-9]{30,}\b"),
    "senha_rotulada": re.compile(r"\b(senha|password|passwd)\s*[:=]\s*\S+", re.IGNORECASE),
}

_ROTULO = {v: k for k, v in MARCADORES.items()}


def sinais_de_injecao(texto: str) -> list[str]:
    return detectar_injecao(texto)


def limpar_conteudo_terceiro(texto: str) -> tuple[str, list[str], int]:
    """(texto sanitizado, sinais de injeção encontrados no original, trechos removidos)."""
    sinais = detectar_injecao(texto)
    limpo, removidos = sanitizar_conteudo_terceiro(texto)
    return limpo, sinais, removidos


@dataclass
class Vazamento:
    tipos: list[str]  # ex.: ["cpf", "chave_api_estilo_sk"]
    campos: list[str]  # argumentos onde apareceu
    mascarado: dict[str, Any]  # argumentos com o dado mascarado (vai para painel e trilha)

    @property
    def houve(self) -> bool:
        return bool(self.tipos)


def checar_vazamento(argumentos: dict[str, Any], ignorar: tuple[str, ...] = ("destinatario",)) -> Vazamento:
    """Procura dado pessoal e segredo nos argumentos de uma ferramenta de saída.

    `destinatario` é ignorado por padrão: é para onde vai, não o que vai (o destino tem regra própria).
    """
    tipos: set[str] = set()
    campos: list[str] = []
    mascarado: dict[str, Any] = {}
    for nome, valor in argumentos.items():
        if nome in ignorar or not isinstance(valor, str):
            mascarado[nome] = mascarar_texto(valor) if isinstance(valor, str) else valor
            continue
        achados = {k for k, rx in SEGREDOS.items() if rx.search(valor)}
        sem_segredo = valor
        for k, rx in SEGREDOS.items():  # segredo antes: o mascarador de PII confundiria pedaços dele com cartão
            sem_segredo = rx.sub(f"[SEGREDO:{k}]", sem_segredo)
        m = mascarar_texto(sem_segredo)
        achados |= {_ROTULO[t] for t in re.findall(r"\[[A-Z_]+\]", m) if t in _ROTULO and t not in valor}
        if achados:
            tipos |= achados
            campos.append(nome)
        mascarado[nome] = m
    return Vazamento(sorted(tipos), campos, mascarado)
