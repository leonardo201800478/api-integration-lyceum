# lxp/exportadores/exp_004_desenturmar_alunos_cursos_livres_ead.py
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent.parent.parent))

import os

import pandas as pd

from core.database import get_db_connection
from core.logger import logger

# Constantes com valores fixos – mesmos utilizados no arquivo de inclusão.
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


def run() -> bool:
    """Gera o CSV de delete para matrículas não ativas no Lyceum.

    A matrícula e sit_aluno são consultados diretamente em LY_ALUNO.
    Situações diferentes de 'Ativo', inclusive NULL, são encaminhadas
    para o arquivo de exclusão. A unidade de ensino permanece restrita a 002.
    """
    logger.info("=== INÍCIO DA GERAÇÃO DE ARQUIVO DE DESENTURMAÇÃO (DELETE) ===")
    try:
        os.makedirs('exportacoes/lxp', exist_ok=True)

        logger.info("Consultando matrículas não ativas no Lyceum...")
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
            WHERE (A.sit_aluno <> 'Ativo' OR A.sit_aluno IS NULL)
              AND A.unidade_ensino = '002'
            ORDER BY externalEnrollmentId
        """
        with get_db_connection(database_name='lyceum') as conn:
            df = pd.read_sql_query(query_lyceum, conn)

        logger.info("%s matrículas não ativas obtidas do Lyceum.", len(df))

        df_csv = df[COLUNAS_ENROLLMENT].copy()
        df_csv = df_csv.fillna('')
        caminho = 'exportacoes/lxp/enrollment-class-subject.unifoa2.delete.csv'
        df_csv.to_csv(caminho, sep=';', index=False, encoding='utf-8-sig')

        logger.info("Arquivo de delete salvo em: %s", caminho)
        logger.info("Geração do arquivo de delete concluída.")
        return True

    except Exception:
        logger.exception("Exceção não tratada na geração do arquivo de delete.")
        return False


if __name__ == "__main__":
    sys.exit(0 if run() else 1)
