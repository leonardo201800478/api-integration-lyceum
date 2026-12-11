#!/usr/bin/env python3
"""
Diagnóstico GET do endpoint LYCEUM /v2/tabela/grades.

O Swagger atual documenta quatro filtros obrigatórios e uma resposta-modelo
singular. page/size não aparecem no contrato publicado. Este teste envia
page/size apenas para verificar empiricamente se são aceitos/respeitados;
respostas repetidas não serão contabilizadas como páginas distintas.

Não acessa nem modifica o banco local e não executa FULL REFRESH.
"""

from __future__ import annotations

import argparse
import json
import logging
import sys
import time
from typing import Any

from core.api_client import get_grade_client
from core.config import config
from core.logger import setup_logger

logger = logging.getLogger("lyceum_sync.diagnostics.grades_pagination")

REQUIRED_FILTERS = (
    "pk[curriculo]",
    "pk[curso]",
    "pk[disciplina]",
    "pk[turno]",
)


def parse_filters(values: list[str]) -> dict[str, str]:
    """Valida e converte os quatro filtros obrigatórios documentados no Swagger."""
    filters: dict[str, str] = {}

    for value in values:
        if "=" not in value:
            raise ValueError(f"Filtro inválido: {value!r}. Use NOME=VALOR.")

        key, filter_value = value.split("=", 1)
        key = key.strip()
        filter_value = filter_value.strip()

        if not key or not filter_value:
            raise ValueError(f"Filtro inválido: {value!r}. Nome e valor são obrigatórios.")
        if key in {"page", "size"}:
            raise ValueError("'page' e 'size' são parâmetros de teste, não filtros.")
        if key not in REQUIRED_FILTERS:
            raise ValueError(
                f"Filtro não documentado: {key!r}. Esperado um dos quatro "
                "parâmetros pk[curriculo], pk[curso], pk[disciplina], pk[turno]."
            )
        if key in filters:
            raise ValueError(f"Filtro informado mais de uma vez: {key}.")

        filters[key] = filter_value

    missing = [key for key in REQUIRED_FILTERS if key not in filters]
    if missing:
        raise ValueError("Filtros obrigatórios ausentes: " + ", ".join(missing))

    return filters


def normalize_response(payload: Any) -> tuple[list[dict[str, Any]], str]:
    """Normaliza resposta singular do Swagger ou listas/envelopes compatíveis."""
    if isinstance(payload, list):
        items = payload
        response_shape = "lista"
    elif isinstance(payload, dict) and "data" in payload:
        data = payload["data"]
        if isinstance(data, list):
            items = data
            response_shape = "envelope_lista"
        elif isinstance(data, dict):
            items = [data]
            response_shape = "envelope_objeto"
        else:
            raise ValueError("Campo 'data' não é objeto nem lista.")
    elif isinstance(payload, dict):
        items = [payload]
        response_shape = "objeto_singular"
    else:
        raise ValueError(
            f"Formato inesperado da resposta: {type(payload).__name__}."
        )

    if any(not isinstance(item, dict) for item in items):
        raise ValueError("A resposta contém registros que não são objetos JSON.")

    return items, response_shape


def fingerprint(items: list[dict[str, Any]]) -> str:
    """Gera assinatura estável para comparar respostas entre páginas."""
    return json.dumps(items, ensure_ascii=False, sort_keys=True, default=str)


def verificar_paginacao(
    filters: dict[str, str],
    start_page: int,
    page_size: int,
    max_pages: int,
) -> bool:
    """Testa resposta e comportamento de page/size sem persistência local."""
    client = get_grade_client()
    seen: dict[str, int] = {}
    total_items = 0
    successful_requests = 0
    repeated_pages = 0

    logger.info(
        "Diagnóstico iniciado | endpoint=/v2/tabela/grades | "
        "filtros_obrigatórios=4 | página_inicial=%d | size=%d | tentativas_página=%d",
        start_page,
        page_size,
        max_pages,
    )
    logger.info(
        "Contrato Swagger: filtros pk[curriculo], pk[curso], "
        "pk[disciplina], pk[turno]; resposta-modelo singular. "
        "page/size não estão documentados."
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
            items, response_shape = normalize_response(payload)
            successful_requests += 1

            signature = fingerprint(items)
            previous_page = seen.get(signature)

            if previous_page is not None:
                repeated_pages += 1
                logger.warning(
                    "Resposta repetida | page=%d igual à page=%d | "
                    "registros=%d | duração=%.2fs. page/size podem estar "
                    "sendo ignorados ou o endpoint pode ser uma consulta "
                    "singular pela chave composta.",
                    page,
                    previous_page,
                    len(items),
                    elapsed,
                )
            else:
                seen[signature] = page
                total_items += len(items)
                logger.info(
                    "Resposta recebida | page=%d | formato=%s | "
                    "registros=%d | duração=%.2fs",
                    page,
                    response_shape,
                    len(items),
                    elapsed,
                )

            if not items:
                logger.info("Resposta vazia na página %d.", page)
                break

        logger.info(
            "Resumo | requisições_sucesso=%d | registros_em_respostas_distintas=%d "
            "| respostas_repetidas=%d",
            successful_requests,
            total_items,
            repeated_pages,
        )

        if successful_requests == 0:
            return False

        if repeated_pages:
            logger.warning(
                "API respondeu aos filtros, mas a paginação não foi comprovada: "
                "houve respostas idênticas entre páginas."
            )
        elif max_pages > 1:
            logger.info(
                "Não houve repetição exata nas respostas testadas. "
                "Isso é evidência de respostas distintas, mas page/size "
                "ainda precisam ser confirmados pelo contrato do fornecedor."
            )

        return True

    except KeyboardInterrupt:
        logger.warning("Diagnóstico interrompido manualmente.")
        raise
    except Exception:
        logger.exception("Falha no diagnóstico do endpoint grades.")
        return False
    finally:
        client.close()


def build_parser() -> argparse.ArgumentParser:
    """Cria a interface de linha de comando do diagnóstico."""
    parser = argparse.ArgumentParser(
        description=(
            "Testa GET /v2/tabela/grades com os quatro filtros obrigatórios "
            "do Swagger e verifica se page/size alteram as respostas."
        )
    )
    parser.add_argument(
        "--filter",
        action="append",
        default=[],
        metavar="NOME=VALOR",
        help="Filtro obrigatório. Informar exatamente os quatro parâmetros Swagger.",
    )
    parser.add_argument(
        "--start-page",
        type=int,
        default=config.API_PAGE_START,
        help="Primeira página enviada no teste (padrão: API_PAGE_START).",
    )
    parser.add_argument(
        "--page-size",
        type=int,
        default=config.API_PAGE_SIZE,
        help="Valor de size enviado no teste (padrão: API_PAGE_SIZE).",
    )
    parser.add_argument(
        "--pages",
        type=int,
        default=3,
        help="Quantidade de requisições com page distintos (padrão: 3).",
    )
    return parser


def main() -> int:
    """Configura logging, valida argumentos e executa o diagnóstico."""
    setup_logger()
    args = build_parser().parse_args()

    if args.start_page < 0 or args.page_size <= 0 or args.pages <= 0:
        logger.error("--start-page deve ser >= 0; --page-size e --pages devem ser > 0.")
        return 2

    try:
        filters = parse_filters(args.filter)
    except ValueError as exc:
        logger.error("%s", exc)
        return 2

    if not all((config.LYCEUM_BASE_URL, config.LYCEUM_USERNAME, config.LYCEUM_PASSWORD)):
        logger.error("Configurações da API incompletas. Verifique o .env.")
        return 2

    return 0 if verificar_paginacao(
        filters=filters,
        start_page=args.start_page,
        page_size=args.page_size,
        max_pages=args.pages,
    ) else 1


if __name__ == "__main__":
    sys.exit(main())
