#!/usr/bin/env python3
"""
sync/sync_ly_grades.py
Sincronização FULL REFRESH da tabela local LY_GRADE.

A origem das chaves de consulta é dbo.VW_QSTIONE_ALUNO_GRADE, sem filtros
de ano ou semestre. Cada combinação distinta de curriculo, curso,
disciplina e turno é consultada uma única vez no endpoint /v2/tabela/grades.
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
from core.logger import logger as _central_logger  # noqa: F401
from models.ly_grade import LyGradeModel

logger = logging.getLogger("lyceum_sync.sync.grades")

VIEW_NAME = "dbo.VW_QSTIONE_ALUNO_GRADE"
REQUIRED_FIELDS = ("curriculo", "curso", "disciplina")
API_KEY_FIELDS = ("curriculo", "curso", "disciplina", "turno")
TOP_N = 5


def buscar_chaves_grade() -> list[dict[str, Any]]:
    """
    Busca todas as combinações de grade existentes na VIEW, sem filtros
    de ano ou semestre.

    A consulta SQL retorna combinações distintas dos quatro campos que
    compõem a chave exigida pelo endpoint de grades.

    Returns:
        Lista de dicionários com os quatro campos usados na chave da API.

    Raises:
        Exception: Erros de conexão ou consulta ao SQL Server são propagados.
    """
    query = f"""
        SELECT DISTINCT
            curriculo,
            curso,
            disciplina,
            turno
        FROM {VIEW_NAME}
        ORDER BY
            curriculo,
            curso,
            disciplina,
            turno
    """

    inicio = time.perf_counter()
    logger.info(
        "Consulta SQL iniciada | banco=%s | view=%s | filtros=nenhum",
        config.SQL_SERVER_DATABASE_LYCEUM,
        VIEW_NAME,
    )
    rows = fetch_all(
        query,
        database_name=config.SQL_SERVER_DATABASE_LYCEUM,
    )
    logger.info(
        "Consulta SQL concluída | linhas=%d | duração=%.2fs",
        len(rows),
        time.perf_counter() - inicio,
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
    Valida e deduplica as quatro partes obrigatórias da chave da API.

    A deduplicação é feita após normalização (conversão para texto e remoção
    de espaços), garantindo no máximo uma chamada por chave composta.

    Returns:
        Tupla contendo as chaves válidas e a quantidade descartada.
    """
    validas = []
    descartadas = 0
    chaves_vistas: set[tuple[str, str, str, str]] = set()

    for chave in chaves:
        normalizada = {
            campo: str(chave.get(campo)).strip()
            if chave.get(campo) is not None
            else ""
            for campo in API_KEY_FIELDS
        }

        if not all(normalizada.values()):
            descartadas += 1
            logger.warning(
                "Chave de grade descartada por campo obrigatório ausente: %s",
                {campo: normalizada[campo] for campo in API_KEY_FIELDS},
            )
            continue

        chave_composta = tuple(normalizada[campo] for campo in API_KEY_FIELDS)
        if chave_composta in chaves_vistas:
            continue

        chaves_vistas.add(chave_composta)
        validas.append(normalizada)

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
    logger.info("Origem: todas as combinações distintas da VIEW, sem filtros.")
    logger.info("=" * 70)

    tempo_inicio = time.perf_counter()
    cliente = None
    chaves_brutas: list[dict[str, Any]] = []
    chaves_validas: list[dict[str, Any]] = []
    grades_brutas: list[dict[str, Any]] = []
    erros_consulta: list[dict[str, Any]] = []
    consultas_404_ignoradas: list[dict[str, Any]] = []
    consultas_realizadas = 0
    consultas_sem_resultado = 0
    grades_descartadas = 0
    persistencia_executada = False
    persistencia_status = "NÃO EXECUTADA"
    motivo_persistencia = "Processo ainda não chegou à etapa de persistência."
    resultado = "NÃO CONCLUÍDO"

    try:
        if not LyGradeModel.create_table():
            logger.error("Não foi possível garantir a existência de LY_GRADE.")
            return False

        resumo_inicial = LyGradeModel.get_summary()
        logger.info("Resumo inicial da tabela: %s", resumo_inicial)

        logger.info(
            "Etapa 1/4 | origem SQL | banco=%s | view=%s",
            config.SQL_SERVER_DATABASE_LYCEUM,
            VIEW_NAME,
        )
        chaves_brutas = buscar_chaves_grade()

        if not chaves_brutas:
            resultado = "CONCLUÍDO SEM ALTERAÇÕES"
            motivo_persistencia = "VIEW sem chaves; tabela local preservada."
            logger.warning(
                "A VIEW não retornou combinações. "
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
            resultado = "CONCLUÍDO SEM ALTERAÇÕES"
            motivo_persistencia = "Nenhuma chave válida; tabela local preservada."
            logger.warning(
                "Nenhuma chave válida para consulta. LY_GRADE será preservada."
            )
            return True

        logger.info(
            "Etapa 2/4 | API Lyceum | endpoint=/v2/tabela/grades | "
            "consultas_previstas=%d",
            len(chaves_validas),
        )
        cliente = get_grade_client()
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

            inicio_consulta = time.perf_counter()
            try:
                grade = cliente.get_grade(**chave)
                consultas_realizadas += 1
            except Exception as exc:
                consultas_realizadas += 1
                resposta = getattr(exc, "response", None)
                status_http = getattr(resposta, "status_code", None)
                motivo = (
                    getattr(resposta, "reason", None)
                    or str(exc)
                    or type(exc).__name__
                )
                erro = {
                    "indice": indice,
                    "total": total,
                    "chave": chave.copy(),
                    "tipo": type(exc).__name__,
                    "status_http": status_http,
                    "motivo": str(motivo),
                }

                # HTTP 404 representa grade inexistente/indisponível para a
                # chave consultada (por exemplo, currículo histórico). Não é
                # falha da sincronização: registra a ocorrência e continua.
                if status_http == 404:
                    consultas_404_ignoradas.append(erro)
                    consultas_sem_resultado += 1
                    logger.warning(
                        "Grade não encontrada na API (HTTP 404; ignorada) | "
                        "índice=%d/%d | chave=%s | motivo=%s",
                        indice,
                        total,
                        chave,
                        motivo,
                    )
                    continue

                erros_consulta.append(erro)
                logger.exception(
                    "Falha na consulta à API | índice=%d/%d | "
                    "status_http=%s | chave=%s",
                    indice,
                    total,
                    status_http if status_http is not None else "N/A",
                    chave,
                )

                # Falhas de autenticação impedem que as demais consultas
                # tenham qualquer chance de sucesso; interrompe sem persistir.
                if status_http in (401, 403):
                    motivo_persistencia = (
                        f"Consultas interrompidas por erro HTTP {status_http}."
                    )
                    logger.error(
                        "Interrompendo consultas por falha de autenticação/autorização."
                    )
                    break

                # Erros individuais são acumulados para diagnóstico. A carga
                # completa será bloqueada ao final se houver qualquer erro.
                continue

            duracao_consulta = time.perf_counter() - inicio_consulta
            if grade is None:
                consultas_sem_resultado += 1
                logger.warning(
                    "API sem registro | índice=%d/%d | chave=%s | duração=%.2fs",
                    indice,
                    total,
                    chave,
                    duracao_consulta,
                )
                continue

            grades_brutas.append(grade)
            logger.info(
                "API OK | índice=%d/%d | chave=%s | duração=%.2fs",
                indice,
                total,
                chave,
                duracao_consulta,
            )

        logger.info(
            "Consultas concluídas | previstas=%d | realizadas=%d | "
            "grades_recebidas=%d | sem_resultado=%d | http_404_ignoradas=%d | erros=%d",
            total,
            consultas_realizadas,
            len(grades_brutas),
            consultas_sem_resultado,
            len(consultas_404_ignoradas),
            len(erros_consulta),
        )

        if erros_consulta:
            resultado = "FALHA NAS CONSULTAS À API"
            motivo_persistencia = (
                "FULL REFRESH bloqueado: uma ou mais consultas à API falharam."
            )
            logger.error(
                "%s | erros=%d. A tabela LY_GRADE será preservada.",
                motivo_persistencia,
                len(erros_consulta),
            )
            return False

        grades_validas, grades_descartadas = validar_grades(grades_brutas)
        logger.info(
            "Grades válidas=%d | descartadas=%d",
            len(grades_validas),
            grades_descartadas,
        )

        # Uma resposta vazia para todas as chaves não deve apagar a tabela local.
        if not grades_validas:
            resultado = "CONCLUÍDO SEM ALTERAÇÕES"
            motivo_persistencia = (
                "Nenhuma grade válida retornada; tabela local preservada."
            )
            logger.warning(
                "Nenhuma grade válida foi retornada pela API. "
                "LY_GRADE será preservada, sem FULL REFRESH."
            )
            return True

        gerar_estatisticas(grades_validas)

        logger.info(
            "Etapa 3/4 | persistência | registros_validados=%d",
            len(grades_validas),
        )
        total_atual = (
            resumo_inicial.get("total_grades")
            if isinstance(resumo_inicial, dict)
            else None
        )
        logger.warning(
            "FULL REFRESH iniciado | registros_atuais=%s | "
            "registros_novos=%d",
            total_atual if total_atual is not None else "não informado",
            len(grades_validas),
        )
        inicio_persistencia = time.perf_counter()
        persistencia_status = "EM EXECUÇÃO"
        motivo_persistencia = "FULL REFRESH em andamento."
        logger.info(
            "Iniciando FULL REFRESH transacional | registros=%d",
            len(grades_validas),
        )
        persistencia_executada = True
        inseridas = LyGradeModel.replace_all(grades_validas)
        logger.info(
            "Inserção finalizada | solicitadas=%d | inseridas=%d | duração=%.2fs",
            len(grades_validas),
            inseridas,
            time.perf_counter() - inicio_persistencia,
        )
        if inseridas != len(grades_validas):
            persistencia_status = "INCOMPLETA"
            motivo_persistencia = (
                f"Foram inseridas {inseridas} de {len(grades_validas)} grades."
            )
            logger.error(
                "Inserção incompleta: %d de %d grades.",
                inseridas,
                len(grades_validas),
            )
            return False

        persistencia_status = "CONCLUÍDA"
        motivo_persistencia = "FULL REFRESH concluído e quantidade conferida."
        resumo_final = LyGradeModel.get_summary()
        logger.info(
            "Etapa 4/4 | conferência pós-carga | resumo_final=%s",
            resumo_final,
        )
        tempo_total = time.perf_counter() - tempo_inicio
        taxa = inseridas / tempo_total if tempo_total > 0 else 0

        resultado = "CONCLUÍDO COM SUCESSO"
        logger.info("SINCRONIA CONCLUÍDA COM SUCESSO | resumo=%s", resumo_final)
        logger.info(
            "Controle final | chaves_view=%d | chaves_validas=%d | "
            "chaves_descartadas=%d | consultas_api=%d | sem_resultado=%d | "
            "grades_recebidas=%d | grades_validas=%d | grades_descartadas=%d | "
            "inseridas=%d",
            len(chaves_brutas),
            len(chaves_validas),
            chaves_descartadas,
            total,
            consultas_sem_resultado,
            len(grades_brutas),
            len(grades_validas),
            grades_descartadas,
            inseridas,
        )
        logger.info(
            "Tempo total=%.2fs | inseridas=%d | taxa=%.2f registros/s",
            tempo_total,
            inseridas,
            taxa,
        )
        return True

    except Exception as exc:
        resultado = "FALHA CRÍTICA"
        if persistencia_status == "EM EXECUÇÃO":
            persistencia_status = "FALHA"
        motivo_persistencia = (
            f"Processo interrompido por {type(exc).__name__}: {exc}"
        )
        logger.exception("Falha crítica durante a sincronização de grades.")
        return False

    finally:
        if cliente is not None:
            try:
                cliente.close()
                logger.info("Sessão da API Lyceum encerrada.")
            except Exception:
                logger.exception("Falha ao encerrar a sessão da API Lyceum.")

        tempo_total = time.perf_counter() - tempo_inicio
        logger.info("=" * 70)
        logger.info("RELATÓRIO FINAL - SINCRONIZAÇÃO LY_GRADE")
        logger.info("=" * 70)
        logger.info(
            "Resultado=%s | chaves_view=%d | chaves_validas=%d | "
            "consultas_previstas=%d | consultas_realizadas=%d | "
            "grades_recebidas=%d | sem_resultado=%d | "
            "http_404_ignoradas=%d | erros=%d",
            resultado,
            len(chaves_brutas),
            len(chaves_validas),
            len(chaves_validas),
            consultas_realizadas,
            len(grades_brutas),
            consultas_sem_resultado,
            len(consultas_404_ignoradas),
            len(erros_consulta),
        )
        logger.info(
            "Persistência=%s | executada=%s | motivo=%s",
            persistencia_status,
            persistencia_executada,
            motivo_persistencia,
        )

        if consultas_404_ignoradas:
            logger.warning(
                "DETALHAMENTO DAS RESPOSTAS HTTP 404 IGNORADAS (%d)",
                len(consultas_404_ignoradas),
            )
            for erro in consultas_404_ignoradas:
                logger.warning(
                    "HTTP 404 ignorado %d/%d | chave=%s | motivo=%s",
                    erro["indice"],
                    erro["total"],
                    erro["chave"],
                    erro["motivo"],
                )

        if erros_consulta:
            logger.error("DETALHAMENTO DAS FALHAS DE CONSULTA (%d)", len(erros_consulta))
            for erro in erros_consulta:
                logger.error(
                    "Erro %d/%d | tipo=%s | HTTP=%s | chave=%s | motivo=%s",
                    erro["indice"],
                    erro["total"],
                    erro["tipo"],
                    erro["status_http"] if erro["status_http"] is not None else "N/A",
                    erro["chave"],
                    erro["motivo"],
                )
        else:
            logger.info("Nenhum erro individual de consulta registrado.")

        logger.info(
            "Tempo total=%.2fs | grades_descartadas=%d",
            tempo_total,
            grades_descartadas,
        )
        logger.info("=" * 70)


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
