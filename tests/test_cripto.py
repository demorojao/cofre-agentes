"""Assinatura híbrida (ML-DSA-65 + Ed25519) e envelope híbrido (X25519 + ML-KEM-768)."""

from __future__ import annotations

import dataclasses
import os
from pathlib import Path

import pytest

from cofre.cripto import ALG_ENVELOPE, AssinaturaHibrida, Chaves, Envelope, ErroCripto


def test_assinatura_hibrida_exige_as_duas_partes(chaves: Chaves) -> None:
    pub = chaves.assinatura.publica()
    a = chaves.assinatura.assinar(b"evento")
    pub.verificar(b"evento", a)
    outra = Chaves.gerar().assinatura.assinar(b"evento")
    with pytest.raises(ErroCripto, match="ML-DSA"):
        pub.verificar(b"evento", AssinaturaHibrida(outra.mldsa, a.ed))  # Ed25519 certa, ML-DSA forjada
    with pytest.raises(ErroCripto, match="Ed25519"):
        pub.verificar(b"evento", AssinaturaHibrida(a.mldsa, outra.ed))  # ML-DSA certa, Ed25519 forjada
    with pytest.raises(ErroCripto):
        pub.verificar(b"outro evento", a)


def test_tamanhos_das_assinaturas_sao_os_do_padrao(chaves: Chaves) -> None:
    a = chaves.assinatura.assinar(b"x")
    assert len(a.mldsa) == 3309 and len(a.ed) == 64  # FIPS 204 ML-DSA-65 e RFC 8032


def test_envelope_abre_so_com_a_chave_e_o_contexto_certos(chaves: Chaves) -> None:
    env = chaves.envelope.publica().cifrar(b"CPF 000.000.001-91", b"evento:7")
    assert env.alg == ALG_ENVELOPE and b"000.000" not in env.cifrado
    assert chaves.envelope.abrir(Envelope.de_json(env.para_json()), b"evento:7") == b"CPF 000.000.001-91"
    with pytest.raises(ErroCripto):
        chaves.envelope.abrir(env, b"evento:8")  # evidência não pode ser trocada de evento
    with pytest.raises(ErroCripto):
        Chaves.gerar().envelope.abrir(env, b"evento:7")
    adulterado = dataclasses.replace(env, cifrado=bytes([env.cifrado[0] ^ 1]) + env.cifrado[1:])
    with pytest.raises(ErroCripto):
        chaves.envelope.abrir(adulterado, b"evento:7")


def test_envelope_depende_da_parte_pos_quantica(chaves: Chaves) -> None:
    env = chaves.envelope.publica().cifrar(b"x", b"c")
    outro = Chaves.gerar().envelope.publica().cifrar(b"x", b"c")
    trocado = dataclasses.replace(env, ct_mlkem=outro.ct_mlkem)  # X25519 certo, ML-KEM de outra chave
    with pytest.raises(ErroCripto):
        chaves.envelope.abrir(trocado, b"c")


def test_envelope_e_aleatorio(chaves: Chaves) -> None:
    pub = chaves.envelope.publica()
    assert pub.cifrar(b"x", b"c").cifrado != pub.cifrar(b"x", b"c").cifrado


def test_chaves_salvas_com_permissao_600_e_recusadas_se_abertas(tmp_path: Path, chaves: Chaves) -> None:
    pasta = tmp_path / "k"
    chaves.salvar(pasta)
    arquivos = list(pasta.glob("*.chave"))
    assert len(arquivos) == 4 and all(oct(f.stat().st_mode & 0o777) == "0o600" for f in arquivos)
    recarregada = Chaves.carregar(pasta)
    assert recarregada.assinatura.publica().impressao() == chaves.assinatura.publica().impressao()
    os.chmod(arquivos[0], 0o644)
    with pytest.raises(ErroCripto, match="permissão"):
        Chaves.carregar(pasta)
