"""Interface de linha de comando (CLI) do ``leitor-docs``."""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

from leitor_docs.core import LeitorDocsError, processar_documento


def _criar_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="leitor-docs",
        description="Leitura de QR Code VIO e OCR offline para CNH e CRLV.",
    )
    parser.add_argument("arquivo", type=Path, help="Caminho para imagem ou arquivo PDF.")
    parser.add_argument(
        "--pagina",
        type=int,
        default=0,
        help="Índice da página em arquivos PDF (padrão: 0).",
    )
    parser.add_argument(
        "--dpi",
        type=int,
        default=250,
        help="Resolução em DPI para PDFs (padrão: 250).",
    )
    parser.add_argument(
        "--payload",
        action="store_true",
        help="Inclui o campo payload com os dados brutos/detalhados lidos.",
    )
    parser.add_argument(
        "--time",
        action="store_true",
        help="Inclui tempo_processamento_ms na saída JSON.",
    )
    parser.add_argument(
        "--classification",
        action="store_true",
        help="Inclui o campo classificacao com os termos encontrados na classificação.",
    )
    return parser


def main(argv: list[str] | None = None) -> int:
    """Executa a CLI do ``leitor-docs`` e imprime o resultado em JSON.

    Args:
        argv: Lista opcional de argumentos CLI; quando ``None``, usa ``sys.argv``.

    Returns:
        Código de saída do processo (``0`` em sucesso, ``1`` em ``LeitorDocsError``).
    """
    args = _criar_parser().parse_args(argv)
    try:
        resultado = processar_documento(
            args.arquivo,
            pagina=args.pagina,
            dpi=args.dpi,
            incluir_payload=args.payload,
            incluir_tempo=args.time,
            incluir_classificacao=args.classification,
        )
    except LeitorDocsError as exc:
        print(f"Erro: {exc}", file=sys.stderr)
        return 1

    print(json.dumps(resultado, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
