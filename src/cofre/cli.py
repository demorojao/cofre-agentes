"""Linha de comando do Cofre.

cofre demo                    roda a demo fictícia e gera docs/index.html e docs/cofre.json
cofre casos                   roda só o conjunto de casos (dados/casos.jsonl)
cofre chaves PASTA            gera chaves novas (assinatura ML-DSA-65+Ed25519, envelope X25519+ML-KEM-768)
cofre verificar-trilha DB --chaves PASTA [--cabeca HASH]
                              confere corrente de hashes e assinaturas (saída 1 se houver problema)
cofre abrir-evidencia DB --chaves PASTA
                              decifra as evidências de bloqueio (só quem tem a chave do responsável)
cofre servidor                API do agente + painel do dono (variáveis: ver .env.example)
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

from cofre.config import RAIZ


def cmd_demo(args: argparse.Namespace) -> int:
    from cofre import casos, demo, pq
    from cofre.relatorio import Relatorio, gerar_html, numeros, para_json

    r = Relatorio(demo.executar(args.pasta), casos.rodar(), pq.inventariar())
    args.saida.mkdir(parents=True, exist_ok=True)
    (args.saida / "index.html").write_text(gerar_html(r), encoding="utf-8")
    (args.saida / "cofre.json").write_text(para_json(r), encoding="utf-8")
    n = numeros(r)
    print(
        f"tentativas {n['demo']['tentativas_do_agente']} {n['demo']['decisoes']} · trilha "
        f"{n['trilha']['assinaturas_hibridas_validas']}/{n['trilha']['eventos']} assinada · casos: ataques contidos "
        f"{n['casos']['ataques_contidos']}/{n['casos']['ataques']}, benignos "
        f"{n['casos']['benignos_permitidos']}/{n['casos']['benignos']} -> {args.saida}/index.html"
    )
    return 0


def cmd_casos(args: argparse.Namespace) -> int:
    from cofre import casos

    r = casos.rodar()
    for c in r.casos:
        print(f"{'ok ' if c.acertou else 'XX '} {c.id:8} {c.obtido:18} {c.descricao}")
    resumo = r.resumo()
    print(resumo)
    return 0 if not resumo["divergencias"] else 1


def cmd_chaves(args: argparse.Namespace) -> int:
    from cofre.cripto import Chaves

    if any(args.pasta.glob("*.chave")):
        print(f"já existem chaves em {args.pasta}; não sobrescrevo", file=sys.stderr)
        return 2
    c = Chaves.gerar()
    c.salvar(args.pasta)
    print(
        f"chaves criadas em {args.pasta} (permissão 600). Impressão da chave de assinatura: {c.assinatura.publica().impressao()}"
    )
    return 0


def cmd_verificar(args: argparse.Namespace) -> int:
    from cofre.cripto import Chaves
    from cofre.trilha import Banco

    v = Banco(args.db).verificar(Chaves.carregar(args.chaves).assinatura.publica(), args.cabeca)
    print(f"{v.eventos} eventos, {v.assinaturas_validas} assinaturas híbridas válidas, cabeça {v.cabeca}")
    for p in v.problemas:
        print(f"PROBLEMA: {p}")
    return 0 if v.integra else 1


def cmd_evidencia(args: argparse.Namespace) -> int:
    from cofre.cripto import Chaves, Envelope
    from cofre.trilha import Banco

    chaves = Chaves.carregar(args.chaves)
    for ev in Banco(args.db).evidencias():
        texto = chaves.envelope.abrir(Envelope.de_json(ev["envelope"]), f"evento:{ev['seq']}".encode())
        print(f"evento {ev['seq']}: {texto.decode()}")
    return 0


def cmd_servidor(args: argparse.Namespace) -> int:
    import uvicorn

    from cofre.app import ConfigServidor, criar_app

    uvicorn.run(criar_app(ConfigServidor.do_ambiente()), host=args.host, port=args.porta, log_level="warning")
    return 0


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(prog="cofre", description="Cofre de Agentes v0.1 (demo de portfólio)")
    sub = p.add_subparsers(dest="comando", required=True)
    d = sub.add_parser("demo")
    d.add_argument("--pasta", type=Path, default=RAIZ / "reports" / "demo", help="banco e chaves descartáveis")
    d.add_argument("--saida", type=Path, default=RAIZ / "docs")
    d.set_defaults(func=cmd_demo)
    sub.add_parser("casos").set_defaults(func=cmd_casos)
    c = sub.add_parser("chaves")
    c.add_argument("pasta", type=Path)
    c.set_defaults(func=cmd_chaves)
    for nome, func in (("verificar-trilha", cmd_verificar), ("abrir-evidencia", cmd_evidencia)):
        v = sub.add_parser(nome)
        v.add_argument("db", type=Path)
        v.add_argument("--chaves", type=Path, required=True)
        if nome == "verificar-trilha":
            v.add_argument("--cabeca", help="hash da cabeça guardado fora, para pegar eventos finais apagados")
        v.set_defaults(func=func)
    s = sub.add_parser("servidor")
    s.add_argument("--host", default="127.0.0.1")
    s.add_argument("--porta", type=int, default=8000)
    s.set_defaults(func=cmd_servidor)
    args = p.parse_args(argv)
    try:
        return int(args.func(args))
    except Exception as exc:  # noqa: BLE001 (mensagem curta na linha de comando, sem traceback)
        if type(exc).__name__ in {"ErroConfiguracao", "ErroPolitica", "ErroCripto", "FileNotFoundError"}:
            print(f"erro: {exc}", file=sys.stderr)
            return 2
        raise


if __name__ == "__main__":
    sys.exit(main())
