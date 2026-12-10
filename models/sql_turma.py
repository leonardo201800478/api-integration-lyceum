#!/usr/bin/env python3
"""
Consultas diretas à tabela LY_TURMA no SQL Server, sem utilização da API.
"""

import logging
from typing import Any

from core.database import fetch_all

logger = logging.getLogger(__name__)


class SQLTurmaModel:
    """Fornece consultas de leitura à tabela LY_TURMA."""

    TABLE_NAME = "LY_TURMA"
    DB_NAME = "lyceum"

    @classmethod
    def get_turmas_abertas(
        cls,
        unidades: list[str] | None = None,
    ) -> list[dict[str, Any]]:
        """
        Retorna turmas abertas da unidade responsável 001.

        Args:
            unidades: Filtro adicional opcional de unidades responsáveis.
                Quando informado, é combinado com o filtro fixo da unidade 001.

        Returns:
            Lista de dicionários com ano, disciplina, semestre, turma, curso
            e unidade_responsavel.
        """
        sql = f"""
            SELECT
                [ano],
                [disciplina],
                [semestre],
                [turma],
                [curso],
                [unidade_responsavel]
            FROM [{cls.TABLE_NAME}]
            WHERE [sit_turma] = 'Aberta'
              AND [unidade_responsavel] = '001'
              AND [ano] = 2026
              AND [semestre] = 2
        """

        params: list[str] = []
        if unidades:
            placeholders = ", ".join("?" for _ in unidades)
            sql += f" AND [unidade_responsavel] IN ({placeholders})"
            params.extend(unidades)

        sql += " ORDER BY [ano], [semestre], [turma], [disciplina]"

        try:
            rows = fetch_all(
                sql,
                tuple(params),
                database_name=cls.DB_NAME,
            )

            result = [
                {
                    "ano": row[0],
                    "disciplina": row[1],
                    "semestre": row[2],
                    "turma": row[3],
                    "curso": row[4],
                    "unidade_responsavel": row[5],
                }
                for row in rows
            ]

            logger.info("Encontradas %s turmas abertas.", len(result))
            return result

        except Exception:
            logger.exception("Erro ao buscar turmas abertas.")
            return []
