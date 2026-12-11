#!/usr/bin/env python3
"""
sync/sync_ly_grades.py
Sincronização FULL REFRESH da tabela local LY_GRADE.

A origem das chaves de consulta é dbo.VW_QSTIONE_ALUNO_GRADE, filtrada
pelos períodos definidos em qstione/config/filtros.py. Cada combinação
distinta é consultada individualmente no endpoint /v2/tabela/grades.
"""

import logging
import os
import sys
import time
from collections import Counter
from datetime import datetime
from pathlib import Path
from typing import Any

# -----------------------------------------------------------------------------
# AJUSTE DE PATH PARA IMPORTAÇÃO DOS MÓDULOS INTERNOS
# -----------------------------------------------------------------------------
RAIZ_PROJETO = Path(__file__).resolve().parent.parent
if str(RAIZ_PROJETO) not in sys.path:
    sys.path.insert(0, str(RAIZ_PROJETO))
    os.chdir(RAIZ_PROJETO)

# -----------------------------------------------------------------------------
# IMPORTAÇÕES INTERNAS
# -----------------------------------------------------------------------------
from core.api_client import get_grade_client
from core.config import config
from core.database import fetch_all
from models.ly_grade import LyGradeModel
from qstione.config.filtros import ANO_VIGENTE, PERIODOS_VIGENTES

logger = logging.getLogger("lyceum_sync.sync.grades")

VIEW_NAME = "dbo.VW_QSTIONE_ALUNO_GRADE"
REQUIRED_FIELDS = ("curriculo", "curso", "disciplina")
API_KEY_FIELDS = ("curriculo", "curso", "disciplina", "turno")
TOP_N = 5


def buscar_chaves_grade() -> list[dict[str, Any]]:
    """
    Busca na VIEW as combinações de grade do período vigente.

    O ano e os semestres são importados da configuração central do Qstione.
    A VIEW deve expor curriculo, curso, disciplina, turno, ano e semestre.

    Returns:
        Lista de dicionários com os quatro campos usados na chave da API.

    Raises:
        ValueError: Se não houver períodos configurados.
        Exception: Erros de conexão ou consulta ao SQL Server são propagados.
    """
    periodos = [int(periodo) for periodo in PERIODOS_VIGENTES]

    if not periodos:
        raise ValueError(
            "PERIODOS_VIGENTES está vazio; consulta à VIEW cancelada."
        )

    placeholders = ", ".join("?" for _ in periodos)
    query = f"""
        SELECT DISTINCT
            curriculo,
            curso,
            disciplina,
            turno
        FROM {VIEW_NAME}
        WHERE ano = ?
          AND semestre IN ({placeholders})
        ORDER BY
            curriculo,
            curso,
            disciplina,
            turno
    """
    parametros = (ANO_VIGENTE, *periodos)

    rows = fetch_all(
        query,
        parametros,
        database_name=config.SQL_SERVER_DATABASE_LYCEUM,
    )

    campos = API_KEY_FIELDS
    return [
        {campo: row[indice] for indice, campo in enumerate(campos)}
        for row in rows
    ]


def validar_chaves_grade(
    chaves: list[dict[str, Any]],
) -> tuple[list[dict[str, Any]], int]:
    """
    Remove chaves sem qualquer um dos quatro filtros obrigatórios da API.

    Returns:
        Tupla contendo as chaves válidas e a quantidade descartada.
    """
    validas = []
    descartadas = 0

    for chave in chaves:
        normalizada = {
            campo: str(chave.get(campo)).strip()
            if chave.get(campo) is not None
            else ""
            for campo in API_KEY_FIELDS
        }

        if all(normalizada.values()):
            validas.append(normalizada)
        else:
            descartadas += 1
            logger.warning(
                "Chave de grade descartada por campo obrigatório ausente: %s",
                {campo: normalizada[campo] for campo in API_KEY_FIELDS},
            )

    return validas, descartadas


def validar_grades(
    grades: list[dict[str, Any]],
) -> tuple[list[dict[str, Any]], int]:
    """
    Valida os campos obrigatórios para persistência na tabela LY_GRADE.

    Returns:
        Tupla contendo grades válidas e quantidade descartada.
    """
    validas = []
    descartadas = 0

    for grade in grades:
        if all(grade.get(campo) not in (None, "") for campo in REQUIRED_FIELDS):
            validas.append(grade)
        else:
            descartadas += 1
            logger.warning(
                "Grade retornada sem campos obrigatórios: %s",
                {campo: grade.get(campo) for campo in REQUIRED_FIELDS},
            )

    return validas, descartadas


def gerar_estatisticas(grades: list[dict[str, Any]]) -> None:
    """Registra estatísticas de auditoria das grades recebidas."""
    if not grades:
        logger.info("Nenhuma grade válida para análise.")
        return

    obrigatorias = sum(1 for grade in grades if grade.get("obrigatoria") == "S")
    logger.info("Estatísticas das grades válidas:")
    logger.info("  Total: %d", len(grades))
    logger.info("  Obrigatórias: %d", obrigatorias)
    logger.info("  Optativas/outras: %d", len(grades) - obrigatorias)

    for campo, titulo in (("curriculo", "currículos"), ("curso", "cursos")):
        contagem = Counter(grade.get(campo, "Não informado") for grade in grades)
        logger.info("  Top %s:", titulo)
        for valor, quantidade in contagem.most_common(TOP_N):
            logger.info("    %s: %d", valor, quantidade)

    series = Counter(grade.get("serie_ideal", "Não informado") for grade in grades)
    logger.info("  Distribuição por série ideal:")
    for serie, quantidade in sorted(series.items(), key=lambda item: str(item[0])):
        logger.info("    Série %s: %d", serie, quantidade)


def run() -> bool:
    """
    Executa a sincronização de grades a partir da VIEW e da API.

    Retorna:
        True quando a sincronização termina ou não há chaves elegíveis.
        False em falha crítica ou divergência na persistência.
    """
    logger.info("=" * 70)
    logger.info("INÍCIO DA SINCRONIA: LY_GRADE")
    logger.info(
        "Período configurado | ano=%s | semestres=%s",
        ANO_VIGENTE,
        PERIODOS_VIGENTES,
    )
    logger.info("=" * 70)

    tempo_inicio = time.perf_counter()
    cliente = None

    try:
        if not LyGradeModel.create_table():
            logger.error("Não foi possível garantir a existência de LY_GRADE.")
            return False

        resumo_inicial = LyGradeModel.get_summary()
        logger.info("Resumo inicial da tabela: %s", resumo_inicial)

        logger.info("Consultando combinações em %s...", VIEW_NAME)
        chaves_brutas = buscar_chaves_grade()

        if not chaves_brutas:
            logger.warning(
                "A VIEW não retornou combinações para o período configurado. "
                "LY_GRADE será preservada, sem executar FULL REFRESH."
            )
            return True

        chaves_validas, chaves_descartadas = validar_chaves_grade(chaves_brutas)
        logger.info(
            "Combinações encontradas=%d | válidas=%d | descartadas=%d",
            len(chaves_brutas),
            len(chaves_validas),
            chaves_descartadas,
        )

        if not chaves_validas:
            logger.warning(
                "Nenhuma chave válida para consulta. LY_GRADE será preservada."
            )
            return True

        cliente = get_grade_client()
        grades_brutas: list[dict[str, Any]] = []
        consultas_sem_resultado = 0

        total = len(chaves_validas)
        for indice, chave in enumerate(chaves_validas, start=1):
            logger.info(
                "Consultando grade %d/%d | currículo=%s | curso=%s | "
                "disciplina=%s | turno=%s",
                indice,
                total,
                chave["curriculo"],
                chave["curso"],
                chave["disciplina"],
                chave["turno"],
            )

            grade = cliente.get_grade(**chave)
            if grade is None:
                consultas_sem_resultado += 1
                logger.warning(
                    "API não retornou grade para a chave: %s",
                    chave,
                )
                continue

            grades_brutas.append(grade)

        logger.info(
            "Consultas concluídas | combinações=%d | grades_recebidas=%d "
            "| sem_resultado=%d",
            total,
            len(grades_brutas),
            consultas_sem_resultado,
        )

        grades_validas, grades_descartadas = validar_grades(grades_brutas)
        logger.info(
            "Grades válidas=%d | descartadas=%d",
            len(grades_validas),
            grades_descartadas,
        )

        # Uma resposta vazia para todas as chaves não deve apagar a tabela local.
        if not grades_validas:
            logger.warning(
                "Nenhuma grade válida foi retornada pela API. "
                "LY_GRADE será preservada, sem FULL REFRESH."
            )
            return True

        gerar_estatisticas(grades_validas)

        logger.info("Iniciando FULL REFRESH de LY_GRADE...")
        if not LyGradeModel.clear_table():
            logger.error("Falha ao limpar LY_GRADE; inserção cancelada.")
            return False

        inseridas = LyGradeModel.batch_insert(grades_validas)
        if inseridas != len(grades_validas):
            logger.error(
                "Inserção incompleta: %d de %d grades.",
                inseridas,
                len(grades_validas),
            )
            return False

        resumo_final = LyGradeModel.get_summary()
        tempo_total = time.perf_counter() - tempo_inicio
        taxa = inseridas / tempo_total if tempo_total > 0 else 0

        logger.info("SINCRONIA CONCLUÍDA | resumo=%s", resumo_final)
        logger.info(
            "Tempo total=%.2fs | inseridas=%d | taxa=%.2f registros/s",
            tempo_total,
            inseridas,
            taxa,
        )
        return True

    except Exception:
        logger.exception("Falha crítica durante a sincronização de grades.")
        return False

    finally:
        if cliente is not None:
            cliente.close()


def main() -> int:
    """Permite executar o sincronizador isoladamente."""
    if not all(
        (
            config.LYCEUM_BASE_URL,
            config.LYCEUM_USERNAME,
            config.LYCEUM_PASSWORD,
        )
    ):
        logger.error(
            "Configurações da API Lyceum incompletas. Verifique o arquivo .env."
        )
        return 1

    return 0 if run() else 1


if __name__ == "__main__":
    sys.exit(main())
