from __future__ import annotations

import sqlite3
from pathlib import Path

from cofre.cli import main


def test_verificar_trilha_pela_cli(tmp_path: Path, capsys) -> None:  # type: ignore[no-untyped-def]
    assert main(["demo", "--pasta", str(tmp_path / "d"), "--saida", str(tmp_path / "o")]) == 0
    db, chaves = tmp_path / "d" / "cofre.db", tmp_path / "d" / "chaves"
    assert main(["verificar-trilha", str(db), "--chaves", str(chaves)]) == 0
    assert main(["abrir-evidencia", str(db), "--chaves", str(chaves)]) == 0
    assert "000.000.001-91" in capsys.readouterr().out  # só quem tem a chave do responsável vê o dado bruto
    with sqlite3.connect(db) as c:
        c.execute("DROP TRIGGER eventos_sem_update")
        c.execute("UPDATE eventos SET tipo='apagado' WHERE seq=2")
    assert main(["verificar-trilha", str(db), "--chaves", str(chaves)]) == 1


def test_chaves_nao_sobrescreve(tmp_path: Path) -> None:
    assert main(["chaves", str(tmp_path / "k")]) == 0
    assert main(["chaves", str(tmp_path / "k")]) == 2


def test_politica_ruim_da_erro_curto(tmp_path: Path, monkeypatch, capsys) -> None:  # type: ignore[no-untyped-def]
    monkeypatch.setenv("COFRE_TOKEN_PAINEL", "x" * 20)
    monkeypatch.setenv("COFRE_POLITICA", str(tmp_path / "nao-existe.toml"))
    monkeypatch.setenv("COFRE_CHAVES", str(tmp_path / "k"))
    main(["chaves", str(tmp_path / "k")])
    assert main(["servidor"]) == 2 and "política inválida" in capsys.readouterr().err
