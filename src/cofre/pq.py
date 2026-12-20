"""Inventário de criptografia e plano pós-quântico, pelo Escudo Pós-Quântico (fixado por commit).

Dois alvos:
- a implantação FICTÍCIA do Cofre (`dados/implantacao-demo/`): TLS, tokens dos agentes, sessão do painel;
- o próprio código do Cofre (`src/cofre/`).

O Escudo aponta Ed25519 e X25519 no código como vulneráveis ao quântico, e está certo: sozinhos, são. Aqui eles são
a metade clássica de esquemas HÍBRIDOS (ML-DSA-65 + Ed25519, X25519 + ML-KEM-768). Este módulo marca isso a partir do
que o scanner encontrou no mesmo arquivo, em vez de esconder o achado.

Prazos de referência: NIST IR 8547 (RSA/ECC obsoletos após 2030, proibidos após 2035). É referência dos EUA, não
obrigação legal no Brasil.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path

from escudo_pq import cbom, plano, scanner

from cofre.config import IMPLANTACAO_DEMO, RAIZ

PRAZOS = [
    {
        "quando": "hoje (v0.1)",
        "o_que": "Trilha assinada com ML-DSA-65 + Ed25519 (as duas precisam valer); evidência "
        "cifrada com X25519 + ML-KEM-768 e AES-256-GCM; SHA-256 na corrente de hashes.",
    },
    {
        "quando": "2027",
        "o_que": "TLS da API do Cofre com grupo híbrido X25519MLKEM768 (o painel interno da demo já "
        "usa); tirar TLS 1.2 com troca ECDHE/RSA.",
    },
    {
        "quando": "2027–2029",
        "o_que": "Token dos agentes: sair de JWT RS256 para assinatura ML-DSA quando houver "
        "padrão JOSE e bibliotecas; até lá, token curto e com rotação. Algoritmo em configuração, não no código.",
    },
    {
        "quando": "até 2030",
        "o_que": "Nenhum RSA/ECC sozinho na implantação (NIST IR 8547: obsoleto após 2030). "
        "Chaves da trilha em HSM ou cofre de chaves, com rotação registrada na própria trilha.",
    },
    {
        "quando": "até 2035",
        "o_que": "Avaliar retirar a metade clássica dos híbridos (proibição após 2035 no NIST IR "
        "8547), mantendo ML-DSA/ML-KEM e considerando SLH-DSA (FIPS 205) para a raiz de confiança.",
    },
]


@dataclass
class AtivoPQ:
    id: str
    algoritmo: str
    primitiva: str
    risco: str
    prioridade: str
    onde: list[str]
    hibrido: bool
    substituto: str


@dataclass
class InventarioPQ:
    alvo: str
    arquivos: int
    achados: int
    por_prioridade: dict[str, int]
    ativos: list[AtivoPQ] = field(default_factory=list)


def _inventario(pasta: Path, alvo: str, com_linha: bool) -> tuple[InventarioPQ, list[cbom.Ativo]]:
    resultado = scanner.escanear(pasta)
    ativos = cbom.montar(resultado)
    resumo = cbom.resumo(resultado, ativos)
    pq_por_arquivo = {(o.arquivo, a.primitiva) for a in ativos if a.risco == "pos_quantico" for o in a.ocorrencias}
    lista = []
    for a in ativos:
        arquivos = sorted({o.arquivo for o in a.ocorrencias})
        onde = sorted({f"{o.arquivo}:{o.linha}" for o in a.ocorrencias}) if com_linha else arquivos
        hibrido = a.risco == "vulneravel_quantico" and all((f, a.primitiva) in pq_por_arquivo for f in arquivos)
        lista.append(AtivoPQ(a.id, a.algoritmo, a.primitiva, a.risco, a.prioridade, onde, hibrido, a.substituto))
    return InventarioPQ(
        alvo,
        int(resumo["arquivos_analisados"]),
        int(resumo["achados"]),  # type: ignore[call-overload]
        dict(resumo["ativos_por_prioridade"]),
        lista,
    ), ativos  # type: ignore[call-overload]


@dataclass
class ResultadoPQ:
    implantacao: InventarioPQ
    codigo: InventarioPQ
    plano: list[plano.Fase]
    prazos: list[dict[str, str]]


def inventariar() -> ResultadoPQ:
    implantacao, ativos_impl = _inventario(IMPLANTACAO_DEMO, "implantação fictícia do Cofre", com_linha=True)
    codigo, _ = _inventario(RAIZ / "src" / "cofre", "código do Cofre", com_linha=False)
    return ResultadoPQ(implantacao, codigo, plano.montar(ativos_impl), PRAZOS)
