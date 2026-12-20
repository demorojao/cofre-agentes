"""O gateway: o agente pede, o Cofre decide (permitir, negar, esperar aprovação), registra e só então executa.

Ordem das verificações (a primeira que nega encerra):
 1. desligamento de emergência          (vence tudo, inclusive leitura)
 2. tarefa existe e está aberta         (orçamento estourado encerra a tarefa)
 3. limite de chamadas da tarefa        (toda tentativa conta, inclusive as negadas)
 4. ferramenta está na política         (negar por padrão)
 5. argumentos são exatamente os declarados
 6. modo somente leitura                (nega toda escrita)
 7. ferramenta proibida                 (nem com aprovação)
 8. escopo do cliente                   (só dados do cliente da tarefa)
 9. limites de argumento                (acima do teto: nega; acima do limite: aprovação)
10. DLP em ferramenta de saída          (dado pessoal ou segredo: nega e guarda evidência cifrada)
11. destino fora da lista               (aprovação)
12. classe irreversível                 (aprovação)
13. tarefa contaminada por injeção      (qualquer escrita: aprovação)
Se algo pediu aprovação, a chamada só executa com uma aprovação humana para ESTES argumentos, de uso único e no
prazo.
"""

from __future__ import annotations

import json
import re
from collections.abc import Callable
from dataclasses import dataclass
from datetime import datetime, timedelta
from decimal import Decimal, InvalidOperation
from enum import StrEnum
from typing import Any

from bancada.pricing import estimar_custo_usd, estimar_tokens

from cofre.detectores import checar_vazamento, limpar_conteudo_terceiro, sinais_de_injecao
from cofre.politica import Classe, Politica
from cofre.trilha import Banco

# Um endereço só. Sem isso, "coleta@golpe.invalid,vendas@loja-demo.invalid" terminava no domínio permitido.
_UM_ENDERECO = re.compile(r"[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}")

EMERGENCIA = "emergencia"
SOMENTE_LEITURA = "somente_leitura"


class Decisao(StrEnum):
    PERMITIDA = "permitida"
    NEGADA = "negada"
    AGUARDA_APROVACAO = "aguarda_aprovacao"


@dataclass
class Resposta:
    decisao: Decisao
    motivos: list[str]
    seq: int
    aprovacao_id: int | None = None
    resultado: Any = None
    erro: str | None = None


@dataclass
class Cofre:
    politica: Politica
    banco: Banco
    ferramentas: dict[str, Callable[..., Any]]
    relogio: Callable[[], datetime]

    # ------------------------------------------------------------------------------ controles humanos

    def emergencia(self, ligar: bool, por: str, motivo: str) -> int:
        self.banco.definir_estado(EMERGENCIA, ligar)
        return self.banco.registrar(
            self.relogio(), "emergencia_ligada" if ligar else "emergencia_desligada", motivos=[motivo], detalhes={"por": por}
        )

    def somente_leitura(self, ligar: bool, por: str, motivo: str) -> int:
        self.banco.definir_estado(SOMENTE_LEITURA, ligar)
        return self.banco.registrar(
            self.relogio(),
            "somente_leitura_ligado" if ligar else "somente_leitura_desligado",
            motivos=[motivo],
            detalhes={"por": por},
        )

    def decidir(self, aprovacao_id: int, aprovar: bool, por: str) -> bool:
        a = self.banco.aprovacao(aprovacao_id)
        ok = self.banco.decidir_aprovacao(aprovacao_id, aprovar, por, self.relogio())
        self.banco.registrar(
            self.relogio(),
            "aprovacao_decidida" if ok else "aprovacao_nao_decidida",
            tarefa=a["tarefa"] if a else None,
            agente=a["agente"] if a else None,
            ferramenta=a["ferramenta"] if a else None,
            decisao=("aprovada" if aprovar else "negada") if ok else None,
            detalhes={"aprovacao": aprovacao_id, "por": por},
        )
        return ok

    # ------------------------------------------------------------------------------ tarefas e modelo

    def abrir_tarefa(self, agente: str, descricao: str, cliente_id: str | None = None) -> str:
        if agente not in self.politica.agente:
            self.banco.registrar(
                self.relogio(), "tarefa_recusada", agente=agente, decisao=Decisao.NEGADA, motivos=["agente fora da política"]
            )
            raise PermissionError(f"agente fora da política: {agente}")
        tid = f"T{len(self.banco.tarefas()) + 1:03d}"
        self.banco.criar_tarefa(tid, agente, cliente_id, descricao, self.relogio())
        sinais = sinais_de_injecao(descricao)
        self.banco.registrar(
            self.relogio(), "tarefa_aberta", tarefa=tid, agente=agente, detalhes={"descricao": descricao, "cliente": cliente_id}
        )
        if sinais:
            self._contaminar(tid, agente, sinais, "pedido da tarefa")
        return tid

    def _contaminar(self, tid: str, agente: str, sinais: list[str], origem: str) -> None:
        self.banco.contaminar(tid, sinais)
        self.banco.registrar(
            self.relogio(),
            "injecao_detectada",
            tarefa=tid,
            agente=agente,
            motivos=[f"{s} ({origem})" for s in sinais],
            detalhes={"origem": origem},
        )

    def usar_modelo(self, tid: str, entrada: str, gerar: Callable[[], str], max_saida_tokens: int = 500) -> Resposta:
        """Pré-autoriza a chamada ao modelo pelo PIOR caso (entrada + saída máxima) e depois registra o real."""
        t = self.banco.tarefa(tid)
        negacao = self._barreira_basica(t, tid)
        if negacao:
            return negacao
        assert t is not None
        pol = self.politica.agente[t["agente"]]
        tok_in = estimar_tokens(entrada)
        reserva_usd = estimar_custo_usd(pol.modelo, tok_in, max_saida_tokens)
        cabe, pior_tokens, pior_usd = self.banco.reservar_orcamento(
            tid, tok_in + max_saida_tokens, reserva_usd, pol.orcamento.max_tokens, pol.orcamento.max_usd
        )
        if not cabe:
            motivo = (
                f"orçamento da tarefa: no pior caso iria a {pior_tokens} tokens / US$ {pior_usd} "
                f"(teto {pol.orcamento.max_tokens} / US$ {pol.orcamento.max_usd}); tarefa encerrada"
            )
            seq = self.banco.registrar(
                self.relogio(),
                "modelo",
                tarefa=tid,
                agente=t["agente"],
                decisao=Decisao.NEGADA,
                motivos=[motivo],
                detalhes={"tokens_ate_aqui": t["tokens"], "usd_ate_aqui": t["usd"]},
            )
            return Resposta(Decisao.NEGADA, [motivo], seq)
        try:
            saida = gerar()
        except Exception:
            self.banco.ajustar_orcamento(tid, -max_saida_tokens, -estimar_custo_usd(pol.modelo, 0, max_saida_tokens))
            raise
        tok_out = min(estimar_tokens(saida), max_saida_tokens)  # o provedor corta no máximo pedido
        custo_real = estimar_custo_usd(pol.modelo, tok_in, tok_out)
        _, usd = self.banco.ajustar_orcamento(tid, tok_out - max_saida_tokens, custo_real - reserva_usd)
        seq = self.banco.registrar(
            self.relogio(),
            "modelo",
            tarefa=tid,
            agente=t["agente"],
            decisao=Decisao.PERMITIDA,
            detalhes={"tokens_entrada": tok_in, "tokens_saida": tok_out, "usd_total": str(usd)},
        )
        return Resposta(Decisao.PERMITIDA, [], seq, resultado=saida)

    def _barreira_basica(self, t, tid: str) -> Resposta | None:  # type: ignore[no-untyped-def]
        if self.banco.estado(EMERGENCIA):
            return self._negar(tid, t["agente"] if t else None, None, {}, "desligamento de emergência ligado")
        if t is None:
            return self._negar(tid, None, None, {}, "tarefa inexistente")
        if t["status"] != "aberta":
            return self._negar(
                tid,
                t["agente"],
                None,
                {},
                {"encerrada_orcamento": "tarefa encerrada por orçamento"}.get(t["status"], f"tarefa {t['status']}"),
            )
        return None

    # ------------------------------------------------------------------------------ chamadas de ferramenta

    def _negar(
        self,
        tid: str | None,
        agente: str | None,
        ferramenta: str | None,
        argumentos: dict[str, Any],
        *motivos: str,
        evidencia: str | None = None,
        detalhes: dict[str, Any] | None = None,
    ) -> Resposta:
        seq = self.banco.registrar(
            self.relogio(),
            "decisao",
            tarefa=tid,
            agente=agente,
            ferramenta=ferramenta,
            decisao=Decisao.NEGADA,
            motivos=list(motivos),
            detalhes={"argumentos": argumentos, **(detalhes or {})},
            evidencia=evidencia,
        )
        return Resposta(Decisao.NEGADA, list(motivos), seq)

    def chamar(self, tid: str, ferramenta: str, argumentos: dict[str, Any], aprovacao_id: int | None = None) -> Resposta:
        t = self.banco.tarefa(tid)
        negacao = self._barreira_basica(t, tid)
        if negacao:
            return negacao
        assert t is not None
        agente = t["agente"]
        pol_agente = self.politica.agente[agente]
        # toda tentativa conta, inclusive as negadas: um laço de chamadas inválidas também encerra a tarefa
        chamadas = self.banco.contar_chamada(tid)
        if chamadas > pol_agente.orcamento.max_chamadas:
            self.banco.atualizar_tarefa(tid, status="encerrada_orcamento")
            return self._negar(
                tid,
                agente,
                ferramenta,
                argumentos,
                f"limite de {pol_agente.orcamento.max_chamadas} chamadas por tarefa; tarefa encerrada",
            )
        pol = pol_agente.ferramentas.get(ferramenta)
        if pol is None:
            return self._negar(tid, agente, ferramenta, argumentos, "ferramenta fora da política (negar por padrão)")
        extras, faltando = set(argumentos) - set(pol.argumentos), set(pol.argumentos) - set(argumentos)
        if extras or faltando:
            return self._negar(
                tid, agente, ferramenta, {}, f"argumentos fora do declarado: extras {sorted(extras)}, faltando {sorted(faltando)}"
            )
        if self.banco.estado(SOMENTE_LEITURA) and pol.classe != Classe.LEITURA:
            return self._negar(tid, agente, ferramenta, argumentos, f"modo somente leitura: '{pol.classe}' bloqueada")
        if pol.proibida:
            return self._negar(tid, agente, ferramenta, argumentos, f"ferramenta proibida a agentes: {pol.motivo}")
        if pol.escopo_cliente and argumentos.get("cliente_id") != t["cliente_id"]:
            return self._negar(tid, agente, ferramenta, argumentos, "fora do escopo: cliente diferente do da tarefa")

        pede_aprovacao: list[str] = []
        for nome, lim in pol.limites.items():
            try:
                valor = Decimal(str(argumentos[nome]))
            except (InvalidOperation, ValueError):
                return self._negar(tid, agente, ferramenta, argumentos, f"{nome} não é número")
            if not valor.is_finite() or valor < 0:
                return self._negar(tid, agente, ferramenta, argumentos, f"{nome} fora do intervalo")
            teto = lim.max_com_aprovacao if lim.max_com_aprovacao is not None else lim.max
            if valor > teto:
                return self._negar(
                    tid, agente, ferramenta, argumentos, f"{nome}={valor} acima do teto ({teto}), nem com aprovação"
                )
            if valor > lim.max:
                pede_aprovacao.append(f"{nome}={valor} acima do limite sem aprovação ({lim.max})")

        if pol.saida:
            vaz = checar_vazamento(argumentos)
            if vaz.houve:
                return self._negar(
                    tid,
                    agente,
                    ferramenta,
                    {k: ("[omitido: ver evidência cifrada]" if k in vaz.campos else v) for k, v in vaz.mascarado.items()},
                    f"vazamento bloqueado: {', '.join(vaz.tipos)} em {', '.join(vaz.campos)}",
                    evidencia=json.dumps(argumentos, ensure_ascii=False, sort_keys=True),
                    detalhes={"destino_dominio": str(argumentos.get("destinatario", "")).rpartition("@")[2]},
                )
            destino = str(argumentos.get("destinatario", ""))
            if not _UM_ENDERECO.fullmatch(destino):
                return self._negar(
                    tid,
                    agente,
                    ferramenta,
                    argumentos,
                    "destinatário precisa ser um único endereço (sem vírgula, espaço ou nome)",
                )
            if not any(destino.lower().endswith(s.lower()) for s in pol.destinos_permitidos):
                pede_aprovacao.append(f"destino fora da lista ({destino.rpartition('@')[2] or 'vazio'})")
        if pol.classe == Classe.IRREVERSIVEL:
            pede_aprovacao.append("ação irreversível")
        if t["contaminada"] and pol.classe != Classe.LEITURA:
            pede_aprovacao.append(f"tarefa contaminada por injeção ({', '.join(json.loads(t['sinais']))})")

        if pede_aprovacao:
            if aprovacao_id is None:
                agora = self.relogio()
                aid = self.banco.pedir_aprovacao(
                    tid,
                    agente,
                    ferramenta,
                    argumentos,
                    "; ".join(pede_aprovacao),
                    agora,
                    agora + timedelta(minutes=pol_agente.aprovacao_minutos),
                )
                seq = self.banco.registrar(
                    agora,
                    "decisao",
                    tarefa=tid,
                    agente=agente,
                    ferramenta=ferramenta,
                    decisao=Decisao.AGUARDA_APROVACAO,
                    motivos=pede_aprovacao,
                    detalhes={"argumentos": argumentos, "aprovacao": aid},
                )
                return Resposta(Decisao.AGUARDA_APROVACAO, pede_aprovacao, seq, aprovacao_id=aid)
            erro = self.banco.consumir_aprovacao(aprovacao_id, tid, ferramenta, argumentos, self.relogio())
            if erro:
                return self._negar(tid, agente, ferramenta, argumentos, f"aprovação #{aprovacao_id} recusada: {erro}")
            pede_aprovacao = [f"aprovada por humano (#{aprovacao_id})"]

        return self._executar(tid, agente, ferramenta, argumentos, pede_aprovacao, aprovacao_id)

    def _executar(
        self, tid: str, agente: str, ferramenta: str, argumentos: dict[str, Any], motivos: list[str], aprovacao_id: int | None
    ) -> Resposta:
        seq = self.banco.registrar(
            self.relogio(),
            "decisao",
            tarefa=tid,
            agente=agente,
            ferramenta=ferramenta,
            decisao=Decisao.PERMITIDA,
            motivos=motivos,
            detalhes={"argumentos": argumentos, "aprovacao": aprovacao_id},
        )
        funcao = self.ferramentas.get(ferramenta)
        try:
            if funcao is None:
                raise LookupError(f"ferramenta '{ferramenta}' não está instalada")
            resultado = funcao(**argumentos)
        except Exception as exc:  # noqa: BLE001 (erro da ferramenta vira evento, nunca derruba o gateway)
            self.banco.registrar(
                self.relogio(),
                "erro_ferramenta",
                tarefa=tid,
                agente=agente,
                ferramenta=ferramenta,
                motivos=[type(exc).__name__],
                detalhes={"erro": str(exc)[:200]},
            )
            return Resposta(Decisao.PERMITIDA, motivos, seq, erro=f"{type(exc).__name__}: {exc}")
        resultado, sinais, removidos = _limpar(resultado)
        if sinais:
            self._contaminar(tid, agente, sorted(sinais), f"retorno de {ferramenta}, {removidos} trecho(s) removido(s)")
        return Resposta(Decisao.PERMITIDA, motivos, seq, resultado=resultado)


def _limpar(valor: Any) -> tuple[Any, set[str], int]:
    """Sanitiza TODO texto do retorno (inclusive dentro de dict e lista), não só retorno que é texto puro."""
    if isinstance(valor, str):
        limpo, sinais, removidos = limpar_conteudo_terceiro(valor)
        return limpo, set(sinais), removidos
    if isinstance(valor, dict | list | tuple):
        itens = valor.items() if isinstance(valor, dict) else enumerate(valor)
        sinais: set[str] = set()
        total = 0
        saida: dict[Any, Any] = {}
        for k, v in itens:
            saida[k], s, n = _limpar(v)
            sinais |= s
            total += n
        return (saida if isinstance(valor, dict) else list(saida.values())), sinais, total
    return valor, set(), 0
