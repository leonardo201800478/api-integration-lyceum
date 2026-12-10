# lxp/exportadores/exp_004_desenturmar_alunos_cursos_livres_ead.py
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent.parent.parent))

import os
from typing import Any

import pandas as pd

from core.api_client import AlunoAPIClient
from core.logger import logger

EXTERNAL_CLASS_SUBJECT_ID = 'd575b0e5-9193-4737-bdc2-567f5bf246f7'
EXTERNAL_CURRICULUM_ID = '998202621'
EXTERNAL_PERIOD_ID = 'ed45c7d0-6e6e-466b-b9d1-43fcd6cbd9d4'
EXTERNAL_ENROLLMENT_STATUS_ID = 'eccd4f88-229c-4458-8177-cacc85cbdbb8'

UNIDADES_ENSINO = {'001', '002'}
SITUACAO_ATIVA = 'Ativo'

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


def _aluno_para_desenturmar(aluno: dict[str, Any]) -> dict[str, str] | None:
    """Transforma aluno não ativo das unidades 001 e 002 no registro do CSV delete.

    A matrícula é o único dado variável; os demais identificadores são fixos.
    """
    situacao = aluno.get('sit_aluno')
    unidade = aluno.get('unidade_ensino')
    matricula = aluno.get('aluno')

    if str(unidade or '').strip() not in UNIDADES_ENSINO:
        return None

    if isinstance(situacao, str) and situacao.strip() == SITUACAO_ATIVA:
        return None

    if matricula is None or not str(matricula).strip():
        logger.warning(
            "Registro não ativo das unidades %s ignorado por não possuir matrícula.",
            ", ".join(sorted(UNIDADES_ENSINO)),
        )
        return None

    return {
        'externalEnrollmentId': str(matricula).strip(),
        'externalClassSubjectId': EXTERNAL_CLASS_SUBJECT_ID,
        'externalCurriculumId': EXTERNAL_CURRICULUM_ID,
        'externalPeriodId': EXTERNAL_PERIOD_ID,
        'startDate': '',
        'endDate': '',
        'externalEnrollmentClassSubjectStatusId': EXTERNAL_ENROLLMENT_STATUS_ID,
        'externalEnrollmentTypeId': '',
        'ext.info.tags': '',
    }


def run(alunos_api: list[dict[str, Any]] | None = None) -> bool:
    """Gera o CSV de delete usando a resposta compartilhada da API.

    Quando alunos_api é fornecido por lxp.main, não realiza nova chamada.
    A consulta própria é mantida para permitir execução isolada do módulo.
    """
    logger.info("=== INÍCIO DA GERAÇÃO DE ARQUIVO DE DESENTURMAÇÃO (DELETE) ===")
    api: AlunoAPIClient | None = None

    try:
        os.makedirs('exportacoes/lxp', exist_ok=True)

        if alunos_api is None:
            logger.info("Consulta isolada: buscando alunos na API Lyceum...")
            api = AlunoAPIClient()
            alunos_api = api.get_alunos()

        if not isinstance(alunos_api, list):
            raise TypeError("A lista de alunos da API Lyceum é inválida.")

        registros = [
            registro
            for aluno in alunos_api
            if isinstance(aluno, dict)
            and (registro := _aluno_para_desenturmar(aluno)) is not None
        ]

        df_csv = pd.DataFrame(registros, columns=COLUNAS_ENROLLMENT)
        caminho = 'exportacoes/lxp/enrollment-class-subject.unifoa2.delete.csv'
        df_csv.to_csv(
            caminho,
            sep=';',
            index=False,
            encoding='utf-8-sig',
        )

        logger.info(
            "%s matrículas não ativas das unidades %s exportadas.",
            len(df_csv),
            ", ".join(sorted(UNIDADES_ENSINO)),
        )
        logger.info("Arquivo de delete salvo em: %s", caminho)
        return True

    except Exception:
        logger.exception("Falha na geração do arquivo de desenturmação.")
        return False

    finally:
        if api is not None:
            api.close()


if __name__ == "__main__":
    sys.exit(0 if run() else 1)
