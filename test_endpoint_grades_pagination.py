#!/usr/bin/env python3
"""
Teste manual de disponibilidade e paginação do endpoint LYCEUM /grades.

Este script consulta somente a API (HTTP GET). Não acessa nem modifica o banco
local e não executa a sincronização FULL REFRESH.

Os filtros são obrigatórios e devem ser informados conforme o contrato vigente
do endpoint, por exemplo: --filter "pk[curriculo]=VALOR".
"""

from __future__ import annotations

import argparse
import logging
import sys
import time
from typing import Any

from core.api_client import get_grade_client
from core.config import config
from core.logger import setup_logger


logger = logging.getLogger("lyceum_sync.diagnostics.grades_pagination")


def parse_filters(values: list[str]) -> dict[str, str]:
    """Converte argumentos key=value em parâmetros de query string."""
    filters: dict[str, str] = {}

    for value in values:
        if "=" not in value:
            raise ValueError(
                f"Filtro inválido: {value!r}. Use o formato nome=valor."
            )

        key, filter_value = value.split("=", 1)
        key = key.strip()
        filter_value = filter_value.strip()

        if not key or not filter_value:
            raise ValueError(
                f"Filtro inválido: {value!r}. Nome e valor são obrigatórios."
            )

        if key in {"page", "size"}:
            raise ValueError(
                "'page' e 'size' são reservados para a paginação; "
                "não os informe em --filter."
            )

        filters[key] = filter_value

    if not filters:
        raise ValueError(
            "A API exige filtros. Informe pelo menos um --filter nome=valor."
        )

    return filters


def extract_items(payload: Any) -> list[dict[str, Any]]:
    """Extrai registros dos formatos de resposta conhecidos da API."""
    if isinstance(payload, list):
        items = payload
    elif isinstance(payload, dict) and "data" in payload:
        items = payload["data"]
    else:
        raise ValueError(
            "Formato inesperado da resposta: "
            f"{type(payload).__name__}."
        )

    if not isinstance(items, list):
        raise ValueError(
            "A propriedade 'data' da resposta não contém uma lista."
        )

    invalid = sum(not isinstance(item, dict) for item in items)
    if invalid:
        raise ValueError(
            f"A página contém {invalid} registro(s) que não são objetos JSON."
        )

    return items


def verificar_paginacao(
    filters: dict[str, str],
    start_page: int,
    page_size: int,
    max_pages: int,
) -> bool:
    """Consulta páginas consecutivas e apresenta duração e volume por página."""
    client = get_grade_client()
    total_records = 0
    successful_pages = 0

    logger.info(
        "Teste de paginação iniciado | endpoint=/v2/tabela/grades | "
        "filtros=%s | página_inicial=%d | tamanho=%d | limite_páginas=%d",
        sorted(filters),
        start_page,
        page_size,
        max_pages,
    )

    try:
        for page in range(start_page, start_page + max_pages):
            params: dict[str, Any] = {
                **filters,
                "page": page,
                "size": page_size,
            }

            started = time.perf_counter()
            payload = client.get("/v2/tabela/grades", params=params)
            elapsed = time.perf_counter() - started
            items = extract_items(payload)

            successful_pages += 1
            total_records += len(items)

            logger.info(
                "Página respondida | page=%d | registros=%d | "
                "acumulado=%d | duração=%.2fs",
                page,
                len(items),
                total_records,
                elapsed,
            )

            if not items:
                logger.info(
                    "Fim dos dados identificado | página vazia=%d.",
                    page,
                )
                break

            if len(items) < page_size:
                logger.info(
                    "Página parcial | page=%d | recebidos=%d | "
                    "solicitados=%d. A próxima página ainda será consultada "
                    "para confirmar o encerramento.",
                    page,
                    len(items),
                    page_size,
                )

        logger.info(
            "Teste concluído | páginas_respondidas=%d | "
            "registros_recebidos=%d",
            successful_pages,
            total_records,
        )
        return successful_pages > 0

    except KeyboardInterrupt:
        logger.warning("Teste interrompido manualmente.")
        raise
    except Exception:
        logger.exception("Falha no teste de paginação do endpoint grades.")
        return False
    finally:
        client.close()


def build_parser() -> argparse.ArgumentParser:
    """Define os argumentos de linha de comando do teste."""
    parser = argparse.ArgumentParser(
        description=(
            "Verifica a resposta do endpoint grades com paginação e filtros "
            "explícitos. Não grava dados no banco."
        ),
        epilog=(
            'Exemplo: python test_endpoint_grades_pagination.py '
            '--filter "pk[curriculo]=VALOR" '
            '--filter "pk[curso]=VALOR" --pages 3'
        ),
    )
    parser.add_argument(
        "--filter",
        action="append",
        default=[],
        metavar="NOME=VALOR",
        help="Filtro exigido pela API. Pode ser repetido.",
    )
    parser.add_argument(
        "--start-page",
        type=int,
        default=config.API_PAGE_START,
        help="Primeira página a consultar (padrão: API_PAGE_START).",
    )
    parser.add_argument(
        "--page-size",
        type=int,
        default=config.API_PAGE_SIZE,
        help="Registros por página (padrão: API_PAGE_SIZE).",
    )
    parser.add_argument(
        "--pages",
        type=int,
        default=3,
        help="Número máximo de páginas a testar (padrão: 3).",
    )
    return parser


def main() -> int:
    """Valida os argumentos, configura logs e executa o teste."""
    setup_logger()
    args = build_parser().parse_args()

    if args.start_page < 0:
        logger.error("--start-page não pode ser negativo.")
        return 2

    if args.page_size <= 0 or args.pages <= 0:
        logger.error("--page-size e --pages devem ser maiores que zero.")
        return 2

    try:
        filters = parse_filters(args.filter)
    except ValueError as exc:
        logger.error("%s", exc)
        return 2

    if not all(
        [config.LYCEUM_BASE_URL, config.LYCEUM_USERNAME, config.LYCEUM_PASSWORD]
    ):
        logger.error(
            "Configurações da API Lyceum incompletas. Verifique o .env."
        )
        return 2

    return 0 if verificar_paginacao(
        filters=filters,
        start_page=args.start_page,
        page_size=args.page_size,
        max_pages=args.pages,
    ) else 1


if __name__ == "__main__":
    sys.exit(main())
