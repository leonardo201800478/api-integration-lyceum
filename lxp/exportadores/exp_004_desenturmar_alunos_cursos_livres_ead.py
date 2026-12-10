# lxp/exportadores/exp_004_desenturmar_alunos_cursos_livres_ead.py
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent.parent.parent))

import os
from typing import Any

import pandas as pd

from core.api_client import AlunoAPIClient
from core.logger import logger

# Constantes com valores fixos – mesmos utilizados no arquivo de inclusão.
EXTERNAL_CLASS_SUBJECT_ID = 'd575b0e5-9193-4737-bdc2-567f5bf246f7'
EXTERNAL_CURRICULUM_ID = '998202621'
EXTERNAL_PERIOD_ID = 'ed45c7d0-6e6e-466b-b9d1-43fcd6cbd9d4'
EXTERNAL_ENROLLMENT_STATUS_ID = 'eccd4f88-229c-4458-8177-cacc85cbdbb8'

UNIDADE_ENSINO = '002'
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
    """Transforma um aluno não ativo da API no registro esperado pelo CSV.

    A matrícula é a única informação variável do registro. Os demais
    identificadores são constantes definidas para a integração LXP.

    Args:
        aluno: Registro retornado pelo endpoint de alunos do Lyceum.

    Returns:
        Registro no layout de enturmação ou None quando o aluno não pertence
        à unidade 002, continua ativo ou não possui matrícula válida.
    """
    situacao = aluno.get('sit_aluno')
    unidade = aluno.get('unidade_ensino')
    matricula = aluno.get('aluno')

    if str(unidade or '').strip() != UNIDADE_ENSINO:
        return None

    # NULL, vazio e qualquer situação diferente de Ativo são elegíveis
    # para desenturmação, conforme a regra definida para este exportador.
    if isinstance(situacao, str) and situacao.strip() == SITUACAO_ATIVA:
        return None

    if matricula is None or not str(matricula).strip():
        logger.warning(
            "Registro não ativo da unidade %s ignorado por não possuir matrícula.",
            UNIDADE_ENSINO,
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


def run() -> bool:
    """Gera o CSV de delete a partir da consulta completa à API Lyceum.

    Não consulta LY_ALUNO local, pois o sincronizador dessa tabela mantém
    somente alunos ativos. A API é a fonte necessária para recuperar também
    os alunos inativos que foram descartados da persistência local.

    Returns:
        True quando o CSV é gerado; False quando ocorre falha na consulta,
        transformação ou gravação.
    """
    logger.info("=== INÍCIO DA GERAÇÃO DE ARQUIVO DE DESENTURMAÇÃO (DELETE) ===")
    api: AlunoAPIClient | None = None

    try:
        os.makedirs('exportacoes/lxp', exist_ok=True)

        logger.info("Consultando todos os alunos na API Lyceum...")
        api = AlunoAPIClient()
        alunos_api = api.get_alunos()

        if not isinstance(alunos_api, list):
            raise TypeError(
                "A API Lyceum não retornou uma lista válida de alunos."
            )

        registros = [
            registro
            for aluno in alunos_api
            if isinstance(aluno, dict)
            and (registro := _aluno_para_desenturmar(aluno)) is not None
        ]

        df_csv = pd.DataFrame(registros, columns=COLUNAS_ENROLLMENT)
        caminho = (
            'exportacoes/lxp/enrollment-class-subject.unifoa2.delete.csv'
        )
        df_csv.to_csv(
            caminho,
            sep=';',
            index=False,
            encoding='utf-8-sig',
        )

        logger.info(
            "%s matrículas não ativas da unidade %s exportadas.",
            len(df_csv),
            UNIDADE_ENSINO,
        )
        logger.info("Arquivo de delete salvo em: %s", caminho)
        logger.info("Geração do arquivo de delete concluída.")
        return True

    except Exception:
        # Em caso de falha da API, não gerar CSV vazio: isso poderia ser
        # interpretado como uma execução válida sem alunos a desenturmar.
        logger.exception(
            "Falha na consulta ou geração do arquivo de desenturmação."
        )
        return False

    finally:
        if api is not None:
            api.close()


if __name__ == "__main__":
    sys.exit(0 if run() else 1)
