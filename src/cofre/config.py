"""Caminhos e constantes. Os dados da demo ficam na raiz do repositório (não vão no pacote)."""

from __future__ import annotations

import os
from datetime import datetime, timedelta, timezone
from pathlib import Path

RAIZ = Path(os.environ.get("COFRE_RAIZ", Path(__file__).resolve().parents[2]))
POLITICA_DEMO = RAIZ / "politicas" / "loja-demo.toml"
CASOS = RAIZ / "dados" / "casos.jsonl"
IMPLANTACAO_DEMO = RAIZ / "dados" / "implantacao-demo"
FUSO = timezone(timedelta(hours=-3), "BRT")  # horário de Brasília, sem horário de verão
INICIO_DEMO = datetime(2026, 12, 21, 9, 0, tzinfo=FUSO)
