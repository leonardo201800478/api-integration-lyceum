# lxp/exportadores/exp_003_enrollment.py
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent.parent.parent))

import os

import pandas as pd

from core.database import execute_query, fetch_one, get_db_connection
from core.logger import logger

# Constantes com valores fixos (UUIDs e IDs)
EXTERNAL_CLASS_SUBJECT_ID = 'd575b0e5-9193-4737-bdc2-567f5bf246f7'
EXTERNAL_CURRICULUM_ID = '998202621'
EXTERNAL_PERIOD_ID = 'ed45c7d0-6e6e-466b-b9d1-43fcd6cbd9d4'
EXTERNAL_ENROLLMENT_STATUS_ID = 'eccd4f88-229c-4458-8177-cacc85cbdbb8'

COLUNAS_ENROLLMENT = [
    'externalEnrollmentId',
    'externalClassSubjectId',
    'externalCurriculumId',
    'externalPeriodId',
    'startDate',
    'endDate',
    'externalEnrollmentClassSubjectStatusId',
    'externalEnrollmentTypeId',
    'ext.info.tags',
]


def criar_tabela_enrollment() -> bool:
    """Cria a tabela local de enturmações no banco LXP, caso ainda não exista.

    Returns:
        True quando a tabela existe ou foi criada; False em caso de falha.
    """
    logger.info("Verificando existência da tabela lxp_enrollment_class_subject...")
    try:
        query_check = """
            SELECT COUNT(*) FROM INFORMATION_SCHEMA.TABLES
            WHERE TABLE_NAME = 'lxp_enrollment_class_subject'
        """
        result = fetch_one(query_check, database_name='lxp')
        if result is None:
            logger.error("fetch_one retornou None ao verificar a tabela LXP.")
            return False

        if result[0] == 0:
            create_sql = """
                CREATE TABLE lxp_enrollment_class_subject (
                    externalEnrollmentId NVARCHAR(50) PRIMARY KEY,
                    externalClassSubjectId NVARCHAR(50) NOT NULL,
                    externalCurriculumId NVARCHAR(50) NOT NULL,
                    externalPeriodId NVARCHAR(50) NULL,
                    startDate DATE NULL,
                    endDate DATE NULL,
                    externalEnrollmentClassSubjectStatusId NVARCHAR(50) NOT NULL,
                    externalEnrollmentTypeId NVARCHAR(50) NULL,
                    ext_info_tags NVARCHAR(50) NULL,
                    created_at DATETIME DEFAULT GETDATE(),
                    updated_at DATETIME DEFAULT GETDATE()
                );
            """
            execute_query(create_sql, database_name='lxp')
            logger.info("Tabela lxp_enrollment_class_subject criada.")
        else:
            logger.info("Tabela lxp_enrollment_class_subject já existe.")
        return True
    except Exception:
        logger.exception("Erro ao verificar/criar tabela lxp_enrollment_class_subject.")
        return False


def _valor_sql(value):
    """Converte valores vazios/NaN do pandas em None para o SQL Server."""
    if pd.isna(value) or value == '':
        return None
    return value


def upsert_enrollment_batch(df: pd.DataFrame) -> bool:
    """Executa o upsert do lote em uma única transação no banco LXP.

    Cada matrícula é aplicada por MERGE, mas todas as operações compartilham
    a mesma conexão. Uma falha interrompe o lote e provoca rollback integral.

    Args:
        df: DataFrame com as colunas definidas em COLUNAS_ENROLLMENT.

    Returns:
        True se todas as matrículas forem persistidas; False caso contrário.
    """
    if df.empty:
        logger.info("Lote de enturmações vazio; nenhum upsert necessário.")
        return True

    logger.info("Iniciando upsert transacional de %s registros...", len(df))
    merge_sql = """
        MERGE lxp_enrollment_class_subject AS target
        USING (SELECT ? AS externalEnrollmentId) AS source
        ON target.externalEnrollmentId = source.externalEnrollmentId
        WHEN MATCHED THEN
            UPDATE SET
                externalClassSubjectId = ?,
                externalCurriculumId = ?,
                externalPeriodId = ?,
                startDate = ?,
                endDate = ?,
                externalEnrollmentClassSubjectStatusId = ?,
                externalEnrollmentTypeId = ?,
                ext_info_tags = ?,
                updated_at = GETDATE()
        WHEN NOT MATCHED THEN
            INSERT (
                externalEnrollmentId, externalClassSubjectId, externalCurriculumId,
                externalPeriodId, startDate, endDate,
                externalEnrollmentClassSubjectStatusId, externalEnrollmentTypeId,
                ext_info_tags
            )
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?);
    """

    try:
        with get_db_connection(database_name='lxp') as conn:
            cursor = conn.cursor()
            try:
                for row in df.itertuples(index=False, name=None):
                    registro = dict(zip(df.columns, row))
                    matricula = registro['externalEnrollmentId']

                    valores = (
                        matricula,
                        registro['externalClassSubjectId'],
                        registro['externalCurriculumId'],
                        _valor_sql(registro['externalPeriodId']),
                        _valor_sql(registro['startDate']),
                        _valor_sql(registro['endDate']),
                        registro['externalEnrollmentClassSubjectStatusId'],
                        _valor_sql(registro['externalEnrollmentTypeId']),
                        _valor_sql(registro['ext.info.tags']),
                        matricula,
                        registro['externalClassSubjectId'],
                        registro['externalCurriculumId'],
                        _valor_sql(registro['externalPeriodId']),
                        _valor_sql(registro['startDate']),
                        _valor_sql(registro['endDate']),
                        registro['externalEnrollmentClassSubjectStatusId'],
                        _valor_sql(registro['externalEnrollmentTypeId']),
                        _valor_sql(registro['ext.info.tags']),
                    )
                    cursor.execute(merge_sql, valores)
            finally:
                cursor.close()

        logger.info("Upsert concluído: %s registros persistidos.", len(df))
        return True
    except Exception:
        logger.exception("Falha no upsert transacional do lote de enturmações.")
        return False


def run() -> bool:
    """Exporta matrículas ativas para inclusão e sincroniza a tabela local LXP.

    A situação e a matrícula são consultadas diretamente em LY_ALUNO.
    Somente alunos com sit_aluno = 'Ativo' são incluídos neste arquivo.
    """
    logger.info("=== INÍCIO DA EXPORTAÇÃO DE ENTURMAÇÕES ===")
    try:
        os.makedirs('exportacoes/lxp', exist_ok=True)

        logger.info("Consultando matrículas ativas no Lyceum...")
        query_lyceum = f"""
            SELECT
                A.aluno AS externalEnrollmentId,
                '{EXTERNAL_CLASS_SUBJECT_ID}' AS externalClassSubjectId,
                '{EXTERNAL_CURRICULUM_ID}' AS externalCurriculumId,
                '{EXTERNAL_PERIOD_ID}' AS externalPeriodId,
                '' AS startDate,
                '' AS endDate,
                '{EXTERNAL_ENROLLMENT_STATUS_ID}' AS externalEnrollmentClassSubjectStatusId,
                '' AS externalEnrollmentTypeId,
                '' AS "ext.info.tags"
            FROM LY_ALUNO A
            WHERE A.sit_aluno = 'Ativo'
              AND A.unidade_ensino IN ('001', '002')
              AND A.ano_ingresso = 2027
              AND A.sem_ingresso IN (1, 21)
            ORDER BY externalEnrollmentId
        """
        with get_db_connection(database_name='lyceum') as conn:
            df = pd.read_sql_query(query_lyceum, conn)

        logger.info("%s matrículas ativas obtidas do Lyceum.", len(df))

        if not criar_tabela_enrollment():
            logger.error("Falha na criação/verificação da tabela LXP. Abortando.")
            return False

        if not df.empty and not upsert_enrollment_batch(df):
            logger.error("Falha no upsert das matrículas ativas. Abortando.")
            return False

        df_csv = df[COLUNAS_ENROLLMENT].copy()
        df_csv = df_csv.fillna('')
        caminho = 'exportacoes/lxp/enrollment-class-subject.unifoa2.csv'
        df_csv.to_csv(caminho, sep=';', index=False, encoding='utf-8-sig')
        logger.info("Arquivo de inclusão salvo em: %s", caminho)
        logger.info("Exportação de matrículas ativas concluída.")
        return True

    except Exception:
        logger.exception("Exceção não tratada na exportação de enturmações.")
        return False


if __name__ == "__main__":
    sys.exit(0 if run() else 1)
