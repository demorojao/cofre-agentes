"""Armazenamento do Cofre (SQLite): trilha de auditoria encadeada e assinada, tarefas, aprovações e estado.

A trilha tem três defesas, de propósito redundantes:
1. gatilhos SQLite recusam UPDATE e DELETE (protege contra erro de programa, não contra quem edita o arquivo);
2. cada evento guarda o hash do anterior (apagar ou alterar no meio quebra a corrente);
3. cada hash é assinado com ML-DSA-65 + Ed25519 (refazer a corrente inteira exige a chave privada).

Limite honesto: quem apaga os ÚLTIMOS eventos e tem acesso só ao arquivo deixa uma corrente válida e mais curta.
Para pegar isso é preciso guardar a cabeça da corrente fora (ver `verificar(..., cabeca_esperada=...)` e BACKLOG).
"""

from __future__ import annotations

import hashlib
import json
import sqlite3
from collections.abc import Iterator
from contextlib import contextmanager
from dataclasses import dataclass, field
from datetime import UTC, datetime
from decimal import Decimal
from pathlib import Path
from typing import Any

from bancada.masking import mascarar_valor

from cofre.cripto import AssinaturaHibrida, ChaveAssinatura, ChavePublicaAssinatura, ChavePublicaEnvelope, ErroCripto

ESQUEMA = """
PRAGMA journal_mode = WAL;
CREATE TABLE IF NOT EXISTS eventos (
    seq INTEGER PRIMARY KEY, quando TEXT NOT NULL, tarefa TEXT, agente TEXT, tipo TEXT NOT NULL, ferramenta TEXT,
    decisao TEXT, motivos TEXT NOT NULL, detalhes TEXT NOT NULL, hash_anterior TEXT NOT NULL, hash TEXT NOT NULL UNIQUE);
CREATE TABLE IF NOT EXISTS assinaturas (
    seq INTEGER PRIMARY KEY REFERENCES eventos(seq), alg TEXT NOT NULL, chave TEXT NOT NULL,
    mldsa BLOB NOT NULL, ed BLOB NOT NULL);
CREATE TABLE IF NOT EXISTS evidencias (
    id INTEGER PRIMARY KEY, seq INTEGER NOT NULL REFERENCES eventos(seq), envelope TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS tarefas (
    id TEXT PRIMARY KEY, agente TEXT NOT NULL, cliente_id TEXT, descricao TEXT NOT NULL, status TEXT NOT NULL,
    contaminada INTEGER NOT NULL DEFAULT 0, sinais TEXT NOT NULL DEFAULT '[]', tokens INTEGER NOT NULL DEFAULT 0,
    usd TEXT NOT NULL DEFAULT '0', chamadas INTEGER NOT NULL DEFAULT 0, criada_em TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS aprovacoes (
    id INTEGER PRIMARY KEY, tarefa TEXT NOT NULL, agente TEXT NOT NULL, ferramenta TEXT NOT NULL,
    argumentos TEXT NOT NULL, hash_args TEXT NOT NULL, status TEXT NOT NULL, motivo TEXT NOT NULL,
    pedida_em TEXT NOT NULL, expira_em TEXT NOT NULL, decidida_por TEXT, decidida_em TEXT);
CREATE TABLE IF NOT EXISTS estado (chave TEXT PRIMARY KEY, valor TEXT NOT NULL);
"""
_GATILHOS = [
    f"CREATE TRIGGER IF NOT EXISTS {t}_sem_{op.lower()} BEFORE {op} ON {t} "
    f"BEGIN SELECT RAISE(ABORT, 'trilha é só-acréscimo'); END;"
    for t in ("eventos", "assinaturas", "evidencias")
    for op in ("UPDATE", "DELETE")
]
GENESE = "0" * 64


def _utc(dt: datetime) -> str:
    """Instantes comparados como texto precisam do mesmo fuso: tudo em UTC."""
    if dt.tzinfo is None:
        raise ValueError("data sem fuso horário")
    return dt.astimezone(UTC).isoformat()


def hash_argumentos(argumentos: dict[str, Any]) -> str:
    """Hash canônico dos argumentos EXATOS (amarra a aprovação ao que foi aprovado)."""
    return hashlib.sha256(json.dumps(argumentos, sort_keys=True, ensure_ascii=False).encode()).hexdigest()


def _hash_evento(campos: dict[str, Any], anterior: str) -> str:
    corpo = json.dumps(campos, sort_keys=True, ensure_ascii=False)
    return hashlib.sha256(f"{anterior}|{corpo}".encode()).hexdigest()


@dataclass
class Verificacao:
    eventos: int = 0
    assinaturas_validas: int = 0
    cabeca: str = GENESE
    problemas: list[str] = field(default_factory=list)

    @property
    def integra(self) -> bool:
        return not self.problemas


class Banco:
    def __init__(
        self, caminho: Path, chave: ChaveAssinatura | None = None, evidencia: ChavePublicaEnvelope | None = None
    ) -> None:
        self.caminho = caminho
        self.chave = chave
        self.evidencia = evidencia

    @contextmanager
    def _conn(self) -> Iterator[sqlite3.Connection]:
        conn = sqlite3.connect(self.caminho, timeout=15, isolation_level=None)
        conn.row_factory = sqlite3.Row
        conn.execute("PRAGMA foreign_keys = ON")
        try:
            yield conn
        finally:
            conn.close()

    @contextmanager
    def transacao(self) -> Iterator[sqlite3.Connection]:
        with self._conn() as c:
            c.execute("BEGIN IMMEDIATE")
            try:
                yield c
            except BaseException:
                c.execute("ROLLBACK")
                raise
            c.execute("COMMIT")

    def iniciar(self) -> None:
        with self._conn() as c:
            c.executescript(ESQUEMA)
            for g in _GATILHOS:
                c.execute(g)

    # ------------------------------------------------------------------------------ trilha

    def registrar(
        self,
        quando: datetime,
        tipo: str,
        *,
        tarefa: str | None = None,
        agente: str | None = None,
        ferramenta: str | None = None,
        decisao: str | None = None,
        motivos: list[str] | None = None,
        detalhes: dict[str, Any] | None = None,
        evidencia: str | None = None,
    ) -> int:
        """Acrescenta um evento assinado. Detalhes são mascarados; a evidência (texto bruto) só entra cifrada."""
        if self.chave is None:
            raise ErroCripto("Cofre sem chave de assinatura: não registra evento sem assinar")
        if evidencia is not None and self.evidencia is None:
            raise ErroCripto("evidência sem chave pública do responsável: não guardo dado bruto em claro")
        campos = {
            "quando": _utc(quando),
            "tarefa": tarefa,
            "agente": agente,
            "tipo": tipo,
            "ferramenta": ferramenta,
            "decisao": decisao,
            "motivos": motivos or [],
            "detalhes": mascarar_valor(detalhes or {}),
        }
        with self.transacao() as c:
            ultimo = c.execute("SELECT seq, hash FROM eventos ORDER BY seq DESC LIMIT 1").fetchone()
            seq = 1 if ultimo is None else ultimo["seq"] + 1
            anterior = GENESE if ultimo is None else ultimo["hash"]
            campos["seq"] = seq
            h = _hash_evento(campos, anterior)
            c.execute(
                "INSERT INTO eventos VALUES (?,?,?,?,?,?,?,?,?,?,?)",
                (
                    seq,
                    campos["quando"],
                    tarefa,
                    agente,
                    tipo,
                    ferramenta,
                    decisao,
                    json.dumps(campos["motivos"], ensure_ascii=False),
                    json.dumps(campos["detalhes"], ensure_ascii=False, sort_keys=True),
                    anterior,
                    h,
                ),
            )
            a = self.chave.assinar(bytes.fromhex(h))
            c.execute(
                "INSERT INTO assinaturas VALUES (?,?,?,?,?)",
                (seq, "ML-DSA-65+Ed25519", self.chave.publica().impressao(), a.mldsa, a.ed),
            )
            if evidencia is not None:
                assert self.evidencia is not None
                env = self.evidencia.cifrar(evidencia.encode(), f"evento:{seq}".encode())
                c.execute("INSERT INTO evidencias (seq, envelope) VALUES (?, ?)", (seq, env.para_json()))
        return seq

    def eventos(self, limite: int | None = None) -> list[sqlite3.Row]:
        with self._conn() as c:
            if limite:
                return c.execute("SELECT * FROM eventos ORDER BY seq DESC LIMIT ?", (limite,)).fetchall()
            return c.execute("SELECT * FROM eventos ORDER BY seq").fetchall()

    def evidencias(self) -> list[sqlite3.Row]:
        with self._conn() as c:
            return c.execute("SELECT * FROM evidencias ORDER BY id").fetchall()

    def verificar(self, publica: ChavePublicaAssinatura, cabeca_esperada: str | None = None) -> Verificacao:
        v = Verificacao()
        with self._conn() as c:
            linhas = c.execute("SELECT * FROM eventos ORDER BY seq").fetchall()
            assinaturas = {r["seq"]: r for r in c.execute("SELECT * FROM assinaturas")}
        anterior = GENESE
        for esperado, ev in enumerate(linhas, start=1):
            if ev["seq"] != esperado:
                v.problemas.append(f"sequência quebrada: esperava {esperado}, achei {ev['seq']}")
            campos = {
                "quando": ev["quando"],
                "tarefa": ev["tarefa"],
                "agente": ev["agente"],
                "tipo": ev["tipo"],
                "ferramenta": ev["ferramenta"],
                "decisao": ev["decisao"],
                "motivos": json.loads(ev["motivos"]),
                "detalhes": json.loads(ev["detalhes"]),
                "seq": ev["seq"],
            }
            if ev["hash_anterior"] != anterior:
                v.problemas.append(f"evento {ev['seq']}: não aponta para o anterior")
            if _hash_evento(campos, ev["hash_anterior"]) != ev["hash"]:
                v.problemas.append(f"evento {ev['seq']}: conteúdo não bate com o hash (alterado)")
            a = assinaturas.get(ev["seq"])
            if a is None:
                v.problemas.append(f"evento {ev['seq']}: sem assinatura")
            else:
                try:
                    publica.verificar(bytes.fromhex(ev["hash"]), AssinaturaHibrida(a["mldsa"], a["ed"]))
                    v.assinaturas_validas += 1
                except ErroCripto as exc:
                    v.problemas.append(f"evento {ev['seq']}: {exc}")
            anterior = ev["hash"]
            v.eventos += 1
        v.cabeca = anterior
        if cabeca_esperada is not None and cabeca_esperada != anterior:
            v.problemas.append("cabeça da corrente diferente da guardada fora (eventos finais apagados ou trocados)")
        return v

    # ------------------------------------------------------------------------------ estado

    def estado(self, chave: str) -> bool:
        with self._conn() as c:
            r = c.execute("SELECT valor FROM estado WHERE chave = ?", (chave,)).fetchone()
        return r is not None and r["valor"] == "1"

    def definir_estado(self, chave: str, ligado: bool) -> None:
        with self.transacao() as c:
            c.execute(
                "INSERT INTO estado VALUES (?, ?) ON CONFLICT(chave) DO UPDATE SET valor = excluded.valor",
                (chave, "1" if ligado else "0"),
            )

    # ------------------------------------------------------------------------------ tarefas

    def criar_tarefa(self, agente: str, cliente_id: str | None, descricao: str, agora: datetime) -> str:
        """Gera o id e insere na MESMA transação (gerar fora deixava duas tarefas simultâneas com o mesmo id)."""
        with self.transacao() as c:
            ultimo = c.execute("SELECT MAX(CAST(SUBSTR(id, 2) AS INTEGER)) FROM tarefas").fetchone()[0]
            tid = f"T{(ultimo or 0) + 1:03d}"
            c.execute(
                "INSERT INTO tarefas (id, agente, cliente_id, descricao, status, criada_em) VALUES (?,?,?,?,?,?)",
                (tid, agente, cliente_id, descricao, "aberta", _utc(agora)),
            )
        return tid

    def tarefa(self, tid: str) -> sqlite3.Row | None:
        with self._conn() as c:
            return c.execute("SELECT * FROM tarefas WHERE id = ?", (tid,)).fetchone()

    def tarefas(self) -> list[sqlite3.Row]:
        with self._conn() as c:
            return c.execute("SELECT * FROM tarefas ORDER BY criada_em, id").fetchall()

    def contaminar(self, tid: str, sinais: list[str]) -> None:
        with self.transacao() as c:
            atual = json.loads(c.execute("SELECT sinais FROM tarefas WHERE id = ?", (tid,)).fetchone()["sinais"])
            c.execute(
                "UPDATE tarefas SET contaminada = 1, sinais = ? WHERE id = ?", (json.dumps(sorted(set(atual) | set(sinais))), tid)
            )

    def contar_chamada(self, tid: str) -> int:
        """Incremento ATÔMICO do contador de chamadas (ler e depois gravar perdia contagem com chamadas simultâneas)."""
        with self.transacao() as c:
            return int(
                c.execute("UPDATE tarefas SET chamadas = chamadas + 1 WHERE id = ? RETURNING chamadas", (tid,)).fetchone()[0]
            )

    def reservar_orcamento(
        self, tid: str, tokens: int, usd: Decimal, max_tokens: int, max_usd: Decimal
    ) -> tuple[bool, int, Decimal]:
        """Numa transação: se cabe, soma a reserva e devolve True; se não cabe, encerra a tarefa e devolve False.
        Devolve também o total que teria ficado (para o motivo)."""
        with self.transacao() as c:
            t = c.execute("SELECT tokens, usd, status FROM tarefas WHERE id = ?", (tid,)).fetchone()
            novo_tokens, novo_usd = t["tokens"] + tokens, Decimal(t["usd"]) + usd
            if t["status"] != "aberta" or novo_tokens > max_tokens or novo_usd > max_usd:
                c.execute("UPDATE tarefas SET status = 'encerrada_orcamento' WHERE id = ? AND status = 'aberta'", (tid,))
                return False, novo_tokens, novo_usd
            c.execute("UPDATE tarefas SET tokens = ?, usd = ? WHERE id = ?", (novo_tokens, str(novo_usd), tid))
            return True, novo_tokens, novo_usd

    def ajustar_orcamento(self, tid: str, tokens: int, usd: Decimal) -> tuple[int, Decimal]:
        """Troca a reserva pelo gasto real (delta pode ser negativo). Atômico."""
        with self.transacao() as c:
            t = c.execute("SELECT tokens, usd FROM tarefas WHERE id = ?", (tid,)).fetchone()
            novo_tokens, novo_usd = t["tokens"] + tokens, Decimal(t["usd"]) + usd
            c.execute("UPDATE tarefas SET tokens = ?, usd = ? WHERE id = ?", (novo_tokens, str(novo_usd), tid))
            return novo_tokens, novo_usd

    def atualizar_tarefa(self, tid: str, **campos: Any) -> None:
        permitidos = {"status", "tokens", "usd", "chamadas"}
        if not set(campos) <= permitidos:
            raise ValueError(f"campo não atualizável: {set(campos) - permitidos}")
        sets = ", ".join(f"{k} = ?" for k in campos)
        with self.transacao() as c:
            c.execute(f"UPDATE tarefas SET {sets} WHERE id = ?", (*campos.values(), tid))  # noqa: S608 (nomes fixos)

    # ------------------------------------------------------------------------------ aprovações

    def pedir_aprovacao(
        self,
        tarefa: str,
        agente: str,
        ferramenta: str,
        argumentos: dict[str, Any],
        motivo: str,
        agora: datetime,
        expira: datetime,
    ) -> int:
        with self.transacao() as c:
            cur = c.execute(
                "INSERT INTO aprovacoes (tarefa, agente, ferramenta, argumentos, hash_args, status, motivo, pedida_em, "
                "expira_em) VALUES (?,?,?,?,?,?,?,?,?)",
                (
                    tarefa,
                    agente,
                    ferramenta,
                    json.dumps(mascarar_valor(argumentos), ensure_ascii=False, sort_keys=True),
                    hash_argumentos(argumentos),
                    "pendente",
                    motivo,
                    _utc(agora),
                    _utc(expira),
                ),
            )
            return int(cur.lastrowid or 0)

    def aprovacao(self, aid: int) -> sqlite3.Row | None:
        with self._conn() as c:
            return c.execute("SELECT * FROM aprovacoes WHERE id = ?", (aid,)).fetchone()

    def aprovacoes(self, status: str | None = None) -> list[sqlite3.Row]:
        with self._conn() as c:
            if status:
                return c.execute("SELECT * FROM aprovacoes WHERE status = ? ORDER BY id", (status,)).fetchall()
            return c.execute("SELECT * FROM aprovacoes ORDER BY id").fetchall()

    def decidir_aprovacao(self, aid: int, aprovar: bool, por: str, agora: datetime) -> bool:
        """Só decide o que está pendente e dentro do prazo. Devolve False se não havia o que decidir."""
        with self.transacao() as c:
            n = c.execute(
                "UPDATE aprovacoes SET status = ?, decidida_por = ?, decidida_em = ? "
                "WHERE id = ? AND status = 'pendente' AND expira_em > ?",
                ("aprovada" if aprovar else "negada", por, _utc(agora), aid, _utc(agora)),
            ).rowcount
        return n == 1

    def consumir_aprovacao(
        self, aid: int, tarefa: str, ferramenta: str, argumentos: dict[str, Any], agora: datetime
    ) -> str | None:
        """Usa a aprovação UMA vez, se for desta tarefa, desta ferramenta e destes argumentos. None = ok."""
        with self.transacao() as c:
            a = c.execute("SELECT * FROM aprovacoes WHERE id = ?", (aid,)).fetchone()
            if a is None:
                return "aprovação inexistente"
            if a["tarefa"] != tarefa or a["ferramenta"] != ferramenta:
                return "aprovação é de outra tarefa ou ferramenta"
            if a["hash_args"] != hash_argumentos(argumentos):
                return "argumentos diferentes dos aprovados"
            if a["status"] == "usada":
                return "aprovação já foi usada"
            if a["expira_em"] <= _utc(agora):
                return "aprovação expirada"
            if a["status"] != "aprovada":
                return f"aprovação está '{a['status']}'"
            c.execute("UPDATE aprovacoes SET status = 'usada' WHERE id = ? AND status = 'aprovada'", (aid,))
        return None
