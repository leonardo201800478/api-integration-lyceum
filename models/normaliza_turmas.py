#!/usr/bin/env python3
"""
Normaliza o campo `curso` de LY_TURMA com base nos cursos associados à
disciplina em LY_GRADE.

Grupos de LY_TURMA com mais de uma turma para a mesma disciplina, ano e
semestre são preservados sem atualização, pois podem representar cursos
distintos.

Execução direta: python -m models.normaliza_turmas
"""

import logging
import os
import sys
from collections import defaultdict
from typing import Any

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from core.database import fetch_all, get_db_connection

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s | %(levelname)s | %(message)s",
    datefmt="%Y-%m-%d %H:%M:%S",
)
logger = logging.getLogger(__name__)

DB_NAME = "lyceum"


def obter_cursos_por_disciplina() -> dict[Any, set[Any]]:
    """Retorna os cursos distintos associados a cada disciplina em LY_GRADE."""
    sql = """
        SELECT DISTINCT disciplina, curso
        FROM LY_GRADE
        WHERE disciplina IS NOT NULL
          AND curso IS NOT NULL
    """
    rows = fetch_all(sql, database_name=DB_NAME)

    resultado: dict[Any, set[Any]] = {}
    for disciplina, curso in rows:
        resultado.setdefault(disciplina, set()).add(curso)

    return resultado


def obter_turmas_por_disciplina_ano_semestre() -> dict[
    tuple[Any, Any, Any], list[tuple[Any, Any]]
]:
    """
    Agrupa turmas por disciplina, ano e semestre.

    Returns:
        Dicionário no formato
        (disciplina, ano, semestre) -> [(turma, curso_atual), ...].
    """
    sql = """
        SELECT disciplina, ano, semestre, turma, curso
        FROM LY_TURMA
        WHERE disciplina IS NOT NULL
          AND ano IS NOT NULL
          AND semestre IS NOT NULL
          AND turma IS NOT NULL
    """
    rows = fetch_all(sql, database_name=DB_NAME)

    agrupado: dict[tuple[Any, Any, Any], list[tuple[Any, Any]]] = defaultdict(list)
    for disciplina, ano, semestre, turma, curso in rows:
        agrupado[(disciplina, ano, semestre)].append((turma, curso))

    return agrupado


def main() -> None:
    """Identifica e aplica atualizações elegíveis no campo LY_TURMA.curso."""
    logger.info("=" * 60)
    logger.info("INICIANDO NORMALIZAÇÃO DO CAMPO 'curso' EM LY_TURMA")
    logger.info("Regra: não atualizar grupos com mais de uma turma")
    logger.info("para a mesma disciplina, ano e semestre.")
    logger.info("=" * 60)

    # 1. Obter o mapeamento disciplina -> cursos em LY_GRADE.
    logger.info("Obtendo disciplinas e cursos da LY_GRADE...")
    disciplina_cursos = obter_cursos_por_disciplina()
    logger.info(
        "Total de disciplinas distintas em LY_GRADE: %s",
        len(disciplina_cursos),
    )

    # Definir o curso de referência para cada disciplina.
    disciplina_para_curso: dict[Any, Any] = {}
    for disciplina, cursos in disciplina_cursos.items():
        if len(cursos) > 1:
            disciplina_para_curso[disciplina] = "999"
        else:
            disciplina_para_curso[disciplina] = next(iter(cursos))

    # 2. Obter turmas agrupadas por disciplina, ano e semestre.
    logger.info("Obtendo turmas da LY_TURMA...")
    turmas_agrupadas = obter_turmas_por_disciplina_ano_semestre()
    logger.info(
        "Total de grupos (disciplina, ano, semestre): %s",
        len(turmas_agrupadas),
    )

    # 3. Preparar atualizações sem alterar grupos ambíguos.
    updates: list[tuple[Any, Any, Any, Any, Any]] = []
    ignorados = 0
    processados = 0

    for (disciplina, ano, semestre), turmas in turmas_agrupadas.items():
        if len(turmas) > 1:
            ignorados += len(turmas)
            logger.debug(
                "Ignorando grupo: disciplina=%r, ano=%s, semestre=%s; "
                "%s turmas podem pertencer a cursos distintos.",
                disciplina,
                ano,
                semestre,
                len(turmas),
            )
            continue

        turma, curso_atual = turmas[0]
        processados += 1

        # Sem correspondência em LY_GRADE, preservar o curso atual.
        if disciplina not in disciplina_para_curso:
            logger.debug(
                "Disciplina %r não encontrada em LY_GRADE. "
                "Mantendo o curso atual.",
                disciplina,
            )
            continue

        curso_novo = disciplina_para_curso[disciplina]
        if curso_atual == curso_novo:
            continue

        updates.append((curso_novo, disciplina, ano, semestre, turma))

    logger.info("Grupos com múltiplas turmas (ignorados): %s", ignorados)
    logger.info("Grupos com uma única turma: %s", processados)
    logger.info("Turmas a serem atualizadas: %s", len(updates))

    # 4. Executar as atualizações preparadas.
    if not updates:
        logger.info("Nenhuma atualização necessária.")
        logger.info("=" * 60)
        logger.info("NORMALIZAÇÃO CONCLUÍDA")
        logger.info("=" * 60)
        return

    logger.info("Aplicando atualizações...")
    total_atualizados = 0
    erros = 0

    with get_db_connection(database_name=DB_NAME) as conn:
        cursor = conn.cursor()
        try:
            update_sql = """
                UPDATE LY_TURMA
                SET curso = ?
                WHERE disciplina = ?
                  AND ano = ?
                  AND semestre = ?
                  AND turma = ?
            """

            for curso_novo, disciplina, ano, semestre, turma in updates:
                try:
                    cursor.execute(
                        update_sql,
                        (curso_novo, disciplina, ano, semestre, turma),
                    )
                    total_atualizados += cursor.rowcount
                except Exception:
                    logger.exception(
                        "Erro ao atualizar turma %s da disciplina %s.",
                        turma,
                        disciplina,
                    )
                    erros += 1
        finally:
            cursor.close()

        conn.commit()

    logger.info("Total de turmas atualizadas: %s", total_atualizados)
    logger.info("Erros: %s", erros)
    logger.info("=" * 60)
    logger.info("NORMALIZAÇÃO CONCLUÍDA")
    logger.info("=" * 60)


if __name__ == "__main__":
    main()
