# lxp/main.py
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent.parent))

import sync.sync_ly_alunos
from core.api_client import AlunoAPIClient
from core.logger import logger
from lxp.exportadores import (
    exp_001_cursos,
    exp_002_curriculum,
    exp_003_enrollment,
    exp_004_desenturmar_alunos_cursos_livres_ead,
)
from models.ly_aluno import AlunoModel

EXPORTADORES = [
    ("Cursos", exp_001_cursos),
    ("Currículos", exp_002_curriculum),
    ("Enturmações", exp_003_enrollment),
]


def run() -> bool:
    """Executa a integração LXP com uma única consulta à API de alunos.

    A resposta completa é compartilhada com a sincronização local e com o
    exportador de desenturmação, evitando uma segunda consulta ao endpoint.
    """
    logger.info("=== INÍCIO DA EXPORTAÇÃO LXP ===")
    api = None

    try:
        logger.info("Consultando alunos na API Lyceum...")
        api = AlunoAPIClient()
        alunos_api = api.get_alunos()

        if not isinstance(alunos_api, list):
            logger.error("A API Lyceum não retornou uma lista válida de alunos.")
            return False

        logger.info("API retornou %s registros de alunos.", len(alunos_api))

        logger.info("Atualizando tabela LY_ALUNO...")
        stats = sync.sync_ly_alunos.run(alunos_api=alunos_api)

        if stats.get("erros", 0) > 0:
            logger.error(
                "Sincronização terminou com %s erro(s). Exportação abortada.",
                stats["erros"],
            )
            return False

        logger.info("Sincronização de alunos concluída.")

        total_alunos = len(AlunoModel.get_all_matriculas())
        logger.info("Total de registros na tabela LY_ALUNO: %s", total_alunos)
        if total_alunos == 0:
            logger.error(
                "Tabela LY_ALUNO está vazia. Abortando exportação para "
                "evitar arquivos de inclusão vazios."
            )
            return False

        sucesso = True

        for nome, modulo in EXPORTADORES:
            try:
                logger.info("Executando exportador: %s", nome)
                if not modulo.run():
                    logger.error("Exportador %s falhou.", nome)
                    sucesso = False
            except Exception:
                logger.exception("Erro crítico no exportador %s.", nome)
                sucesso = False

        try:
            logger.info("Executando exportador: Desenturmações (delete)")
            if not exp_004_desenturmar_alunos_cursos_livres_ead.run(
                alunos_api=alunos_api
            ):
                logger.error("Exportador de desenturmações falhou.")
                sucesso = False
        except Exception:
            logger.exception("Erro crítico no exportador de desenturmações.")
            sucesso = False

        if sucesso:
            logger.info("=== EXPORTAÇÃO LXP CONCLUÍDA ===")
        else:
            logger.error("=== EXPORTAÇÃO LXP FINALIZOU COM FALHAS ===")

        return sucesso

    except Exception:
        logger.exception("Erro crítico durante a exportação LXP.")
        return False

    finally:
        if api is not None:
            api.close()


if __name__ == "__main__":
    sys.exit(0 if run() else 1)
