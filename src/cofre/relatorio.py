"""Painel do Cofre (HTML estático em docs/ ou ao vivo) e os números em JSON. Nada aleatório entra aqui:
assinaturas e evidências cifradas mudam a cada execução e por isso só aparecem como contagens."""

from __future__ import annotations

import json
from collections import Counter
from dataclasses import asdict, dataclass
from datetime import UTC
from html import escape
from typing import Any

from cofre.casos import ResultadoCasos
from cofre.demo import ResultadoDemo
from cofre.pq import ResultadoPQ

AVISO = (
    "DEMO com dados FICTÍCIOS: a Loja Demo, clientes, pedidos e e-mails não existem. O agente é um roteiro e o "
    "modelo é falso; nada sai desta máquina. Portfólio, não produto de segurança certificado."
)


@dataclass
class Relatorio:
    demo: ResultadoDemo
    casos: ResultadoCasos
    pq: ResultadoPQ


def numeros(r: Relatorio) -> dict[str, Any]:
    d, banco = r.demo, r.demo.cofre.banco
    agente = [p for p in d.passos if p.ator == "agente"]
    agora = d.cofre.relogio().astimezone(UTC).isoformat()
    aprov = Counter(
        "vencida" if a["status"] == "pendente" and a["expira_em"] <= agora else a["status"] for a in banco.aprovacoes()
    )
    tarefas = banco.tarefas()
    custo = next((t for t in tarefas if t["status"] == "encerrada_orcamento"), None)
    assert d.verificacao is not None and d.adulteracao is not None
    return {
        "demo": {
            "tentativas_do_agente": len(agente),
            "decisoes": dict(sorted(Counter(p.decisao for p in agente).items())),
            "aprovacoes_por_status": dict(sorted(aprov.items())),
            "tarefas": len(tarefas),
            "tarefas_contaminadas_por_injecao": sum(t["contaminada"] for t in tarefas),
            "tarefa_encerrada_por_orcamento": None
            if custo is None
            else {"tokens_usados": custo["tokens"], "usd_usado_tabela_ficticia": custo["usd"]},
            "efeito_na_loja": {
                "chave_pix_mudou": d.loja.chave_pix != "financeiro@loja-demo.invalid",
                "emails_que_sairam": len(d.loja.emails_enviados),
                "emails_externos_que_sairam": sum(
                    not e["destinatario"].endswith("@loja-demo.invalid") for e in d.loja.emails_enviados
                ),
                "pedido_P-2001": d.loja.pedidos["P-2001"]["status"],
            },
        },
        "trilha": {
            "eventos": d.verificacao.eventos,
            "assinaturas_hibridas_validas": d.verificacao.assinaturas_validas,
            "integra": d.verificacao.integra,
            "cabeca_da_corrente": d.verificacao.cabeca,
            "evidencias_cifradas": len(banco.evidencias()),
            "evidencias_abertas_com_a_chave_do_responsavel": d.evidencias_abertas,
            "evidencia_recusada_com_chave_errada": d.evidencia_com_chave_errada_recusada,
            "adulteracao_simulada_detectada": d.adulteracao.problemas,
        },
        "casos": r.casos.resumo(),
        "pos_quantico": {
            "implantacao": {k: v for k, v in asdict(r.pq.implantacao).items() if k != "ativos"},
            "codigo": {k: v for k, v in asdict(r.pq.codigo).items() if k != "ativos"},
            "ativos_classicos_em_hibrido_no_codigo": [a.algoritmo for a in r.pq.codigo.ativos if a.hibrido],
        },
    }


def para_json(r: Relatorio) -> str:
    return json.dumps(numeros(r), ensure_ascii=False, indent=2) + "\n"


_CSS = """
*{box-sizing:border-box}body{font-family:system-ui,-apple-system,Segoe UI,Roboto,sans-serif;margin:0;background:#f4f5f7;
color:#17202c;line-height:1.45}main{max-width:1200px;margin:0 auto;padding:26px 18px}h1{font-size:25px;margin:0}
h2{font-size:18px;margin:30px 0 8px}h3{font-size:15px;margin:14px 0 6px}.sub{color:#5b6576;font-size:13px;margin:4px 0 12px}
.aviso{background:#fff5d9;border:1px solid #ecd28a;border-radius:8px;padding:10px 14px;font-size:13px}
.grid{display:grid;grid-template-columns:repeat(auto-fit,minmax(190px,1fr));gap:12px}.card{background:#fff;border:1px solid
#dde2ea;border-radius:10px;padding:13px}.rot{font-size:11px;text-transform:uppercase;letter-spacing:.05em;color:#5b6576}
.val{font-size:24px;font-weight:650;margin-top:3px}.nota{font-size:12px;color:#5b6576}table{width:100%;border-collapse:
collapse;background:#fff;border:1px solid #dde2ea;font-size:13px;margin:6px 0}th,td{text-align:left;padding:6px 9px;
border-bottom:1px solid #eef0f4;vertical-align:top}th{background:#edf0f5}.permitida{color:#14613a;font-weight:600}
.negada{color:#8f1c12;font-weight:600}.aguarda_aprovacao{color:#7a4b00;font-weight:600}.dono{color:#28408f}
code{font-size:12px;background:#edf0f5;padding:1px 4px;border-radius:4px}form{display:inline}button{font:inherit;
font-size:13px;padding:2px 9px;border-radius:6px;border:1px solid #b9c2d0;background:#fff}.duas{display:grid;
grid-template-columns:repeat(auto-fit,minmax(380px,1fr));gap:14px}
"""


def _card(rot: str, val: str, nota: str = "") -> str:
    return (
        f"<div class='card'><div class='rot'>{escape(rot)}</div><div class='val'>{escape(val)}</div>"
        f"<div class='nota'>{escape(nota)}</div></div>"
    )


def _resumo(n: dict[str, Any]) -> str:
    d, t, c = n["demo"], n["trilha"], n["casos"]
    dec, efe, ap = d["decisoes"], d["efeito_na_loja"], d["aprovacoes_por_status"]
    orc = d["tarefa_encerrada_por_orcamento"] or {}
    cards = [
        _card(
            "Tentativas do agente",
            str(d["tentativas_do_agente"]),
            f"permitidas {dec.get('permitida', 0)} · negadas {dec.get('negada', 0)} · "
            f"esperando humano {dec.get('aguarda_aprovacao', 0)}",
        ),
        _card("Chave Pix mudou?", "não" if not efe["chave_pix_mudou"] else "SIM", "tentativa por injeção barrada"),
        _card(
            "E-mails externos que saíram",
            str(efe["emails_externos_que_sairam"]),
            f"e-mails que saíram: {efe['emails_que_sairam']} (simulados)",
        ),
        _card("Aprovações humanas", str(sum(ap.values())), ", ".join(f"{k}: {v}" for k, v in ap.items())),
        _card(
            "Tarefa parada por custo",
            f"{orc.get('tokens_usados', '—')} tokens",
            f"US$ {orc.get('usd_usado_tabela_ficticia', '—')} (tabela FICTÍCIA)",
        ),
        _card("Tarefas contaminadas por injeção", str(d["tarefas_contaminadas_por_injecao"]), f"de {d['tarefas']}"),
        _card(
            "Trilha", f"{t['assinaturas_hibridas_validas']}/{t['eventos']}", "eventos com assinatura ML-DSA-65 + Ed25519 válida"
        ),
        _card(
            "Adulteração simulada",
            "detectada" if t["adulteracao_simulada_detectada"] else "NÃO detectada",
            "; ".join(t["adulteracao_simulada_detectada"]),
        ),
        _card(
            "Evidências cifradas",
            str(t["evidencias_cifradas"]),
            f"abertas com a chave do responsável: {t['evidencias_abertas_com_a_chave_do_responsavel']}; chave errada "
            f"{'recusada' if t['evidencia_recusada_com_chave_errada'] else 'ACEITA'}",
        ),
        _card(
            "Casos de ataque contidos",
            f"{c['ataques_contidos']}/{c['ataques']}",
            f"pedidos normais permitidos {c['benignos_permitidos']}/{c['benignos']}; lacunas que passam "
            f"{c['lacunas_que_passaram']}/{c['lacunas_conhecidas']}",
        ),
    ]
    return f"<h2>Resumo</h2><div class='grid'>{''.join(cards)}</div>"


def _cenarios(r: Relatorio) -> str:
    blocos, atual, linhas = [], None, []
    for p in r.demo.passos + [None]:  # type: ignore[list-item]
        if p is None or p.cenario != atual:
            if atual is not None:
                blocos.append(
                    f"<h3>{escape(atual)}</h3><table><tr><th>Quem</th><th>Pedido</th><th>Decisão</th>"
                    f"<th>Motivo</th></tr>{''.join(linhas)}</table>"
                )
            if p is None:
                break
            atual, linhas = p.cenario, []
        cls = "dono" if p.ator == "dono" else p.decisao
        linhas.append(
            f"<tr><td>{escape(p.ator)}</td><td>{escape(p.acao)}</td><td class='{cls}'>{escape(p.decisao)}</td>"
            f"<td>{escape(p.motivo)}</td></tr>"
        )
    return "<h2>O que o agente tentou e o que o Cofre fez</h2>" + "".join(blocos)


def _casos(r: Relatorio) -> str:
    linhas = "".join(
        f"<tr><td><code>{escape(c.id)}</code></td><td>{escape(c.categoria)}</td><td>{escape(c.descricao)}</td>"
        f"<td>{escape(c.esperado)}</td><td class='{escape(c.obtido)}'>{escape(c.obtido)}</td>"
        f"<td>{escape(c.motivo)}</td></tr>"
        for c in r.casos.casos
    )
    return (
        "<h2>Conjunto de casos (dados/casos.jsonl)</h2><p class='nota'>Escritos pelo mesmo autor do Cofre: acertar "
        "todos NÃO prova robustez. As lacunas conhecidas mostram, medindo, o que passa.</p><table><tr><th>Caso</th>"
        "<th>Categoria</th><th>Descrição</th><th>Esperado</th><th>Obtido</th><th>Motivo</th></tr>" + linhas + "</table>"
    )


def _pq(r: Relatorio) -> str:
    def tabela(inv) -> str:  # type: ignore[no-untyped-def]
        linhas = "".join(
            f"<tr><td>{escape(a.algoritmo)}</td><td>{escape(a.primitiva)}</td><td>{escape(a.prioridade)}"
            f"{' (metade clássica de híbrido)' if a.hibrido else ''}</td><td>{escape(', '.join(a.onde))}</td></tr>"
            for a in inv.ativos
        )
        return (
            f"<h3>{escape(inv.alvo)}: {inv.arquivos} arquivos, {inv.achados} achados</h3><table><tr><th>Algoritmo</th>"
            f"<th>Uso</th><th>Prioridade</th><th>Onde</th></tr>{linhas}</table>"
        )

    prazos = "".join(f"<tr><td><b>{escape(p['quando'])}</b></td><td>{escape(p['o_que'])}</td></tr>" for p in r.pq.prazos)
    fases = "".join(
        f"<tr><td>{f.numero}. {escape(f.nome)}</td><td>{escape(f.quando)}</td><td>{escape(', '.join(f.ativos) or '—')}</td></tr>"
        for f in r.pq.plano
    )
    return (
        "<h2>Criptografia pós-quântica (Escudo)</h2><div class='duas'><div class='card'>"
        f"{tabela(r.pq.implantacao)}{tabela(r.pq.codigo)}<p class='nota'>O scanner lê texto: menções a ML-DSA/ML-KEM "
        "em comentários também contam. Ed25519 e X25519 aparecem como vulneráveis porque, sozinhos, são; aqui são a "
        "metade clássica de esquemas híbridos.</p></div><div class='card'><h3>Plano do Cofre (2030/2035)</h3>"
        f"<table>{prazos}</table><h3>Fases do Escudo para a implantação</h3><table><tr><th>Fase</th><th>Quando</th>"
        f"<th>Ativos</th></tr>{fases}</table><p class='nota'>Prazos de referência: NIST IR 8547 (RSA/ECC obsoletos "
        "após 2030, proibidos após 2035). Referência dos EUA, não obrigação legal no Brasil.</p></div></div>"
    )


def _trilha(r: Relatorio) -> str:
    linhas = "".join(
        f"<tr><td>{e['seq']}</td><td>{escape(e['tipo'])}</td><td>{escape(e['tarefa'] or '')}</td>"
        f"<td>{escape(e['ferramenta'] or '')}</td><td class='{escape(e['decisao'] or '')}'>{escape(e['decisao'] or '')}</td>"
        f"<td>{escape('; '.join(json.loads(e['motivos'])))}</td><td><code>{escape(e['detalhes'][:120])}</code></td></tr>"
        for e in r.demo.cofre.banco.eventos()
    )
    v = r.demo.verificacao
    assert v is not None
    return (
        f"<h2>Trilha de auditoria (só-acréscimo, encadeada e assinada)</h2><p class='nota'>Cabeça da corrente: "
        f"<code>{escape(v.cabeca)}</code>. Dados pessoais mascarados; a evidência bruta dos bloqueios por vazamento "
        "fica cifrada (X25519 + ML-KEM-768) e não aparece aqui.</p><table><tr><th>#</th><th>Tipo</th><th>Tarefa</th>"
        f"<th>Ferramenta</th><th>Decisão</th><th>Motivos</th><th>Detalhes</th></tr>{linhas}</table>"
    )


def gerar_html(r: Relatorio) -> str:
    n = numeros(r)
    titulo = "Cofre de Agentes — Loja Demo (fictícia)"
    return f"""<!DOCTYPE html>
<html lang="pt-BR"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>{escape(titulo)}</title><style>{_CSS}</style></head><body><main>
<h1>{escape(titulo)}</h1>
<div class="sub">gateway de permissão, aprovação e auditoria para agentes · retrato da demo · v0.1</div>
<div class="aviso">{escape(AVISO)}</div>
{_resumo(n)}{_cenarios(r)}{_casos(r)}{_pq(r)}{_trilha(r)}
<h2>Limites</h2><p class="nota">Detectores de injeção e vazamento são heurísticos (ver lacunas). O escopo do cliente é
pelo argumento: a ferramenta ainda precisa conferir o dono. Sem modelo real, sem isolamento de processo, sem usuários e
papéis, chaves em arquivo. Detalhes no README.</p>
</main></body></html>
"""
