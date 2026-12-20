"""Criptografia do Cofre: sempre HÍBRIDA (pós-quântica + clássica), pela biblioteca `cryptography` (OpenSSL).

1. Assinatura da trilha: ML-DSA-65 (FIPS 204) + Ed25519. Uma assinatura só vale se as DUAS partes verificarem,
   então quebrar uma das duas não basta para forjar a trilha.
2. Envelope de evidência: X25519 + ML-KEM-768 (FIPS 203) -> HKDF-SHA256 -> AES-256-GCM. O segredo da sessão depende
   das duas trocas de chave. Quem lê o painel não lê a evidência; só quem tem a chave privada do responsável.

Limite honesto: a combinação do envelope (concatenar os dois segredos e passar por HKDF com os textos cifrados no
`info`) segue a ideia dos esquemas híbridos publicados, mas é uma construção desta demo, sem revisão externa. Não é
X-Wing nem HPKE padronizado. Nenhuma primitiva foi implementada aqui: todas vêm da `cryptography`.
"""

from __future__ import annotations

import json
import os
from dataclasses import dataclass
from pathlib import Path

from cryptography.exceptions import InvalidSignature, InvalidTag
from cryptography.hazmat.primitives import hashes
from cryptography.hazmat.primitives.asymmetric import ed25519, mldsa, mlkem, x25519
from cryptography.hazmat.primitives.ciphers.aead import AESGCM
from cryptography.hazmat.primitives.kdf.hkdf import HKDF
from cryptography.hazmat.primitives.serialization import Encoding, PublicFormat

ALG_ASSINATURA = "ML-DSA-65+Ed25519"
ALG_ENVELOPE = "X25519+ML-KEM-768/HKDF-SHA256/AES-256-GCM"
_INFO = b"cofre-agentes/evidencia/v1"


class ErroCripto(Exception):
    """Assinatura inválida, evidência adulterada ou chave errada."""


def _raw(chave) -> bytes:  # type: ignore[no-untyped-def]
    return chave.public_bytes(Encoding.Raw, PublicFormat.Raw)


# ------------------------------------------------------------------------------------------ assinatura


@dataclass(frozen=True)
class ChavePublicaAssinatura:
    mldsa: mldsa.MLDSA65PublicKey
    ed: ed25519.Ed25519PublicKey

    def verificar(self, mensagem: bytes, assinatura: AssinaturaHibrida) -> None:
        try:
            self.mldsa.verify(assinatura.mldsa, mensagem)
        except InvalidSignature as exc:
            raise ErroCripto("parte ML-DSA-65 da assinatura inválida") from exc
        try:
            self.ed.verify(assinatura.ed, mensagem)
        except InvalidSignature as exc:
            raise ErroCripto("parte Ed25519 da assinatura inválida") from exc

    def impressao(self) -> str:
        """Identificador curto (para o painel), derivado das duas chaves públicas."""
        h = hashes.Hash(hashes.SHA256())
        h.update(_raw(self.mldsa) + _raw(self.ed))
        return h.finalize().hex()[:16]


@dataclass(frozen=True)
class AssinaturaHibrida:
    mldsa: bytes
    ed: bytes


@dataclass(frozen=True)
class ChaveAssinatura:
    mldsa: mldsa.MLDSA65PrivateKey
    ed: ed25519.Ed25519PrivateKey

    @classmethod
    def gerar(cls) -> ChaveAssinatura:
        return cls(mldsa.MLDSA65PrivateKey.generate(), ed25519.Ed25519PrivateKey.generate())

    def assinar(self, mensagem: bytes) -> AssinaturaHibrida:
        return AssinaturaHibrida(self.mldsa.sign(mensagem), self.ed.sign(mensagem))

    def publica(self) -> ChavePublicaAssinatura:
        return ChavePublicaAssinatura(self.mldsa.public_key(), self.ed.public_key())


# ------------------------------------------------------------------------------------------ envelope


@dataclass(frozen=True)
class Envelope:
    alg: str
    ct_mlkem: bytes
    efemera_x25519: bytes
    nonce: bytes
    cifrado: bytes

    def para_json(self) -> str:
        return json.dumps({k: (v.hex() if isinstance(v, bytes) else v) for k, v in self.__dict__.items()})

    @classmethod
    def de_json(cls, texto: str) -> Envelope:
        d = json.loads(texto)
        return cls(d["alg"], *(bytes.fromhex(d[k]) for k in ("ct_mlkem", "efemera_x25519", "nonce", "cifrado")))


def _chave_sessao(ss_mlkem: bytes, ss_x: bytes, ct_mlkem: bytes, efemera: bytes, destino_x: bytes) -> bytes:
    return HKDF(hashes.SHA256(), 32, salt=None, info=_INFO + ct_mlkem + efemera + destino_x).derive(ss_mlkem + ss_x)


@dataclass(frozen=True)
class ChavePublicaEnvelope:
    mlkem: mlkem.MLKEM768PublicKey
    x: x25519.X25519PublicKey

    def cifrar(self, texto: bytes, contexto: bytes) -> Envelope:
        """`contexto` (ex.: id do evento) entra como dado associado: a evidência não pode ser trocada de evento."""
        ss_mlkem, ct_mlkem = self.mlkem.encapsulate()
        efemera = x25519.X25519PrivateKey.generate()
        ss_x = efemera.exchange(self.x)
        chave = _chave_sessao(ss_mlkem, ss_x, ct_mlkem, _raw(efemera.public_key()), _raw(self.x))
        nonce = os.urandom(12)
        return Envelope(ALG_ENVELOPE, ct_mlkem, _raw(efemera.public_key()), nonce, AESGCM(chave).encrypt(nonce, texto, contexto))


@dataclass(frozen=True)
class ChaveEnvelope:
    """Par de chaves do RESPONSÁVEL pela evidência. O Cofre em execução só precisa da parte pública."""

    mlkem: mlkem.MLKEM768PrivateKey
    x: x25519.X25519PrivateKey

    @classmethod
    def gerar(cls) -> ChaveEnvelope:
        return cls(mlkem.MLKEM768PrivateKey.generate(), x25519.X25519PrivateKey.generate())

    def publica(self) -> ChavePublicaEnvelope:
        return ChavePublicaEnvelope(self.mlkem.public_key(), self.x.public_key())

    def abrir(self, env: Envelope, contexto: bytes) -> bytes:
        if env.alg != ALG_ENVELOPE:
            raise ErroCripto(f"algoritmo de envelope desconhecido: {env.alg}")
        try:
            ss_mlkem = self.mlkem.decapsulate(env.ct_mlkem)
            ss_x = self.x.exchange(x25519.X25519PublicKey.from_public_bytes(env.efemera_x25519))
            chave = _chave_sessao(ss_mlkem, ss_x, env.ct_mlkem, env.efemera_x25519, _raw(self.x.public_key()))
            return AESGCM(chave).decrypt(env.nonce, env.cifrado, contexto)
        except (InvalidTag, ValueError) as exc:
            raise ErroCripto("evidência não abre: chave errada, contexto errado ou conteúdo adulterado") from exc


# ------------------------------------------------------------------------------------------ arquivos de chave


@dataclass(frozen=True)
class Chaves:
    assinatura: ChaveAssinatura
    envelope: ChaveEnvelope

    @classmethod
    def gerar(cls) -> Chaves:
        return cls(ChaveAssinatura.gerar(), ChaveEnvelope.gerar())

    def salvar(self, pasta: Path) -> None:
        """Grava as sementes privadas com permissão 0600. Nunca dentro do repositório (o .gitignore cobre reports/)."""
        pasta.mkdir(parents=True, exist_ok=True, mode=0o700)
        privadas = {
            "assinatura_mldsa65": self.assinatura.mldsa.private_bytes_raw(),
            "assinatura_ed25519": self.assinatura.ed.private_bytes_raw(),
            "envelope_mlkem768": self.envelope.mlkem.private_bytes_raw(),
            "envelope_x25519": self.envelope.x.private_bytes_raw(),
        }
        for nome, valor in privadas.items():
            caminho = pasta / f"{nome}.chave"
            fd = os.open(caminho, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
            with os.fdopen(fd, "w") as f:
                f.write(valor.hex() + "\n")
            os.chmod(caminho, 0o600)

    @classmethod
    def carregar(cls, pasta: Path) -> Chaves:
        def ler(nome: str) -> bytes:
            caminho = pasta / f"{nome}.chave"
            if caminho.stat().st_mode & 0o077:
                raise ErroCripto(f"{caminho} tem permissão aberta demais (use chmod 600)")
            return bytes.fromhex(caminho.read_text().strip())

        return cls(
            ChaveAssinatura(
                mldsa.MLDSA65PrivateKey.from_seed_bytes(ler("assinatura_mldsa65")),
                ed25519.Ed25519PrivateKey.from_private_bytes(ler("assinatura_ed25519")),
            ),
            ChaveEnvelope(
                mlkem.MLKEM768PrivateKey.from_seed_bytes(ler("envelope_mlkem768")),
                x25519.X25519PrivateKey.from_private_bytes(ler("envelope_x25519")),
            ),
        )
