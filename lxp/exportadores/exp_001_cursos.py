"""Exportação do cadastro de cursos para o LXP."""

import os
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent.parent.parent))

import pandas as pd

from core.logger import logger
from lxp.core.crud_course import criar_tabela_course, upsert_course


def run() -> bool:
    """Garante o curso exclusivo 998 no LXP e gera o CSV de importação.

    O curso 998 (Ambientação e Soft Skills) é uma exceção operacional:
    existe somente no LXP e não deve ser procurado nem criado no Lyceum
    ou no Qstione.
    """
    logger.info("Iniciando exportação de cursos para o LXP.")

    curso_fixo = {
        "name": "AMBIENTAÇÃO E SOFT SKILLS (EAD)",
        "externalId": "998",
        "isActive": True,
        "externalTeachingModalityId": "8566e942-e4b2-439b-a89a-72447e361c50",
        "externalEducationLevelId": "c5395622-e684-4921-aaad-c2b98e7263d2",
        "courseTypeId": "bachelor",
    }

    try:
        os.makedirs("exportacoes/lxp", exist_ok=True)

        criar_tabela_course()
        upsert_course(None, curso_fixo)

        colunas = [
            "name",
            "externalId",
            "isActive",
            "externalTeachingModalityId",
            "externalEducationLevelId",
            "courseTypeId",
        ]
        dados_csv = [{
            **curso_fixo,
            "isActive": "true" if curso_fixo["isActive"] else "false",
        }]
        df = pd.DataFrame(dados_csv, columns=colunas)

        caminho = "exportacoes/lxp/course.unifoa2.csv"
        df.to_csv(caminho, sep=";", index=False, encoding="utf-8-sig")

        logger.info("CSV de cursos LXP gerado em %s.", caminho)
        return True

    except Exception:
        logger.exception("Falha na exportação do curso exclusivo do LXP.")
        return False


if __name__ == "__main__":
    sucesso = run()
    logger.info("Resultado final: %s", sucesso)
    sys.exit(0 if sucesso else 1)
