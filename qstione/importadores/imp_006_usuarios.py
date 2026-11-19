"""
qstione/importadores/imp_006_usuarios.py
Importador para tabela imp_006_usuarios.

A população de usuários é a união de três fontes:
1. docentes presentes nas turmas elegíveis do período vigente;
2. coordenadores cadastrados em LY_COORDENACAO nos cursos das faculdades
   incluídas, mesmo sem turma/disciplina docente;
3. membros ativos do NDE presentes em imp_nde_membros, mesmo sem turma ou
   vínculo docente no período vigente.

O NUM_FUNC é utilizado como identificador do usuário. Para coordenadores e
membros NDE sem turma, o cadastro é localizado diretamente em LY_DOCENTE pelo
mailbox.
"""

import logging
import os
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)

from core.database import get_db_connection
from qstione.config.filtros import (
    ANO_VIGENTE,
    FACULDADES_INCLUIDAS,
    PERIODOS_VIGENTES,
    SITUACAO_TURMA_VALIDA,
)
from qstione.core.transformacoes import (
    converter_minusculas,
    extrair_usuario_email,
    truncar_texto,
)
from qstione.core.validacoes import validar_email, validar_nome
from qstione.importadores.imp_002_disciplina import MAPEAMENTO_CURSOS

LOG_DIR = os.path.join(ROOT, "logs")
os.makedirs(LOG_DIR, exist_ok=True)
LOG_FILE = os.path.join(LOG_DIR, "imp_006_usuarios.log")

logger = logging.getLogger("imp_006_usuarios")
logger.setLevel(logging.DEBUG)
logger.handlers.clear()
file_handler = logging.FileHandler(LOG_FILE, encoding="utf-8")
file_handler.setFormatter(logging.Formatter("%(asctime)s | %(levelname)s | %(message)s"))
logger.addHandler(file_handler)
logger.propagate = False

DEBUG_NUM_FUNC = "6980"


class ImportadorUsuarios:
    """Importa docentes elegíveis, coordenadores e membros ativos do NDE."""

    def __init__(self):
        self.periodos_placeholders = ','.join(['?'] * len(PERIODOS_VIGENTES))
        self.faculdades_placeholders = ','.join(['?'] * len(FACULDADES_INCLUIDAS))
        logger.info("=" * 90)
        logger.info(
            "INÍCIO imp_006_usuarios | ANO=%s | PERIODOS=%s | FACULDADES=%s | DEBUG_NUM_FUNC=%s",
            ANO_VIGENTE, PERIODOS_VIGENTES, FACULDADES_INCLUIDAS, DEBUG_NUM_FUNC
        )
        logger.info("LOG_FILE=%s", LOG_FILE)

    def _tabela_existe(self, nome_tabela: str) -> bool:
        try:
            with get_db_connection(database_name='qstione') as conn:
                return conn.execute("""
                    SELECT 1 FROM INFORMATION_SCHEMA.TABLES
                    WHERE TABLE_NAME = ? AND TABLE_TYPE = 'BASE TABLE'
                """, (nome_tabela,)).fetchone() is not None
        except Exception:
            logger.exception("Erro ao verificar existência da tabela %s", nome_tabela)
            return False

    def _indice_existe(self, nome_indice: str) -> bool:
        try:
            with get_db_connection(database_name='qstione') as conn:
                return conn.execute("SELECT 1 FROM sys.indexes WHERE name = ?", (nome_indice,)).fetchone() is not None
        except Exception:
            logger.exception("Erro ao verificar índice %s", nome_indice)
            return False

    def _criar_tabela(self):
        if self._tabela_existe('imp_006_usuarios'):
            return
        logger.info("Criando tabela imp_006_usuarios")
        try:
            with get_db_connection(database_name='qstione') as conn:
                conn.execute("""
                    CREATE TABLE imp_006_usuarios (
                        matriculaUsuario NVARCHAR(20) NOT NULL,
                        codigoUsuario NVARCHAR(24) NULL,
                        emailUsuario NVARCHAR(100) NOT NULL,
                        nomeUsuario NVARCHAR(64) NOT NULL,
                        data_criacao DATETIME2 DEFAULT GETDATE(),
                        data_atualizacao DATETIME2 DEFAULT GETDATE(),
                        PRIMARY KEY (matriculaUsuario)
                    )
                """)
                conn.commit()
            if not self._indice_existe('idx_usuarios_email'):
                with get_db_connection(database_name='qstione') as conn:
                    conn.execute("CREATE INDEX idx_usuarios_email ON imp_006_usuarios(emailUsuario)")
                    conn.commit()
        except Exception:
            logger.exception("Erro ao criar tabela/índice")

    @staticmethod
    def _curso_unificado(curso):
        """Aplica o mesmo mapeamento de cursos do imp_002."""
        if curso is None or str(curso).strip() == '':
            return '999'
        curso = str(curso).strip()
        return MAPEAMENTO_CURSOS.get(curso, (curso, curso))[0]

    def _diagnosticar_num_func(self, conn):
        """Registra o caminho do NUM_FUNC de diagnóstico nas tabelas de origem."""
        nf = DEBUG_NUM_FUNC
        logger.info("===== DIAGNÓSTICO ESPECÍFICO NUM_FUNC=%s =====", nf)

        queries = {
            "1_td_ano_periodo": ("""
                SELECT td.ano, td.periodo, td.turma, td.disciplina, td.num_func
                FROM LY_TURMA_DOCENTE td
                WHERE td.num_func = ?
                ORDER BY td.ano, td.periodo, td.turma, td.disciplina
            """, (nf,)),
            "2_td_periodo_vigente": (f"""
                SELECT td.ano, td.periodo, td.turma, td.disciplina, td.num_func
                FROM LY_TURMA_DOCENTE td
                WHERE td.num_func = ?
                  AND td.ano = ?
                  AND td.periodo IN ({self.periodos_placeholders})
                ORDER BY td.ano, td.periodo, td.turma, td.disciplina
            """, (nf, ANO_VIGENTE, *PERIODOS_VIGENTES)),
            "3_td_com_turma": (f"""
                SELECT td.ano, td.periodo, td.turma, td.disciplina, td.num_func,
                       t.curso, t.sit_turma
                FROM LY_TURMA_DOCENTE td
                LEFT JOIN LY_TURMA t
                  ON t.ano = td.ano
                 AND t.semestre = td.periodo
                 AND t.turma = td.turma
                 AND t.disciplina = td.disciplina
                WHERE td.num_func = ?
                  AND td.ano = ?
                  AND td.periodo IN ({self.periodos_placeholders})
                ORDER BY td.ano, td.periodo, td.turma, td.disciplina
            """, (nf, ANO_VIGENTE, *PERIODOS_VIGENTES)),
            "4_turma_com_faculdade": (f"""
                SELECT td.ano, td.periodo, td.turma, td.disciplina, td.num_func,
                       t.curso, t.sit_turma, c.faculdade
                FROM LY_TURMA_DOCENTE td
                LEFT JOIN LY_TURMA t
                  ON t.ano = td.ano
                 AND t.semestre = td.periodo
                 AND t.turma = td.turma
                 AND t.disciplina = td.disciplina
                LEFT JOIN LY_CURSO c ON c.curso = t.curso
                WHERE td.num_func = ?
                  AND td.ano = ?
                  AND td.periodo IN ({self.periodos_placeholders})
                ORDER BY td.ano, td.periodo, td.turma, td.disciplina
            """, (nf, ANO_VIGENTE, *PERIODOS_VIGENTES)),
            "5_docente": ("""
                SELECT d.num_func, d.mailbox, d.nome_social, d.nome_compl
                FROM LY_DOCENTE d
                WHERE d.num_func = ?
            """, (nf,)),
            "6_coordenacao": (f"""
                SELECT DISTINCT co.num_func, co.curso, c.faculdade
                FROM LY_COORDENACAO co
                INNER JOIN LY_CURSO c ON c.curso = co.curso
                WHERE co.num_func = ?
                  AND c.faculdade IN ({self.faculdades_placeholders})
                ORDER BY co.curso
            """, (nf, *FACULDADES_INCLUIDAS)),
        }

        for nome, (sql, params) in queries.items():
            try:
                rows = conn.execute(sql, params).fetchall()
                logger.info("[%s] quantidade=%d", nome, len(rows))
                for row in rows:
                    logger.info("[%s] %s", nome, row)
            except Exception:
                logger.exception("[%s] ERRO", nome)

        logger.info("===== FIM DIAGNÓSTICO NUM_FUNC=%s =====", nf)

    def _obter_nde_usuarios(self):
        """
        Obtém os membros NDE ativos da tabela de apoio do Qstione e resolve
        seus dados cadastrais em LY_DOCENTE pelo mailbox.

        O NDE não depende de turma vigente: um membro ativo deve existir no
        IMP-006 mesmo sem qualquer vínculo em LY_TURMA_DOCENTE.
        """
        try:
            with get_db_connection(database_name='qstione') as conn:
                rows_nde = conn.execute("""
                    SELECT DISTINCT
                        LTRIM(RTRIM(emailMembro)) AS emailMembro
                    FROM imp_nde_membros
                    WHERE emailMembro IS NOT NULL
                      AND LTRIM(RTRIM(emailMembro)) <> ''
                      AND UPPER(LTRIM(RTRIM(status))) = 'S'
                """).fetchall()
        except Exception:
            logger.exception("Erro ao consultar membros NDE ativos.")
            return []

        emails = []
        vistos = set()
        for row in rows_nde:
            email = converter_minusculas(str(row[0]).strip())
            if not validar_email(email) or email in vistos:
                continue
            vistos.add(email)
            emails.append(email)

        if not emails:
            logger.info("NDE ativos: 0")
            return []

        # O IN é montado em blocos para não depender de limites pequenos de
        # parâmetros do driver/SQL Server.
        resultado = []
        bloco = 500

        try:
            with get_db_connection(database_name='lyceum') as conn:
                for inicio in range(0, len(emails), bloco):
                    parte = emails[inicio:inicio + bloco]
                    placeholders = ','.join('?' for _ in parte)
                    rows_docentes = conn.execute(f"""
                        SELECT DISTINCT
                            d.num_func,
                            d.mailbox,
                            COALESCE(d.nome_social, d.nome_compl) AS nome_completo,
                            d.cpf,
                            CAST(NULL AS NVARCHAR(30)) AS curso
                        FROM LY_DOCENTE d
                        WHERE LOWER(LTRIM(RTRIM(d.mailbox))) IN ({placeholders})
                    """, tuple(parte)).fetchall()
                    resultado.extend(rows_docentes)
        except Exception:
            logger.exception("Erro ao resolver membros NDE em LY_DOCENTE.")
            return []

        encontrados = {converter_minusculas(str(r[1]).strip()) for r in resultado if r[1] is not None}
        logger.info(
            "NDE ativos: %d | encontrados em LY_DOCENTE: %d | não encontrados: %d",
            len(emails), len(encontrados), len(set(emails) - encontrados)
        )

        for email in sorted(set(emails) - encontrados):
            logger.warning("NDE ativo não localizado em LY_DOCENTE pelo mailbox: %s", email)

        return resultado

    def obter_dados_lyceum(self):
        """
        A população é a união de:
        1. docentes encontrados em LY_TURMA_DOCENTE nas turmas elegíveis;
        2. coordenadores encontrados em LY_COORDENACAO para cursos das
           faculdades incluídas, mesmo sem turma;
        3. membros NDE ativos de imp_nde_membros, mesmo sem turma.

        A inclusão de coordenadores e NDE é feita como população de usuários,
        não como população de turmas. O restante do fluxo de transformação e
        reconstrução da tabela permanece inalterado.
        """
        query = f"""
            SELECT DISTINCT
                td.num_func,
                d.mailbox,
                COALESCE(d.nome_social, d.nome_compl) AS nome_completo,
                d.cpf,
                t.curso
            FROM LY_TURMA_DOCENTE td
            INNER JOIN LY_TURMA t
                ON t.ano = td.ano
               AND t.semestre = td.periodo
               AND t.turma = td.turma
               AND t.disciplina = td.disciplina
            LEFT JOIN LY_CURSO c
                ON c.curso = t.curso
            INNER JOIN LY_DOCENTE d
                ON d.num_func = td.num_func
            WHERE td.ano = ?
              AND td.periodo IN ({self.periodos_placeholders})
              AND t.sit_turma = ?
              AND (
                    t.curso IS NULL
                    OR c.faculdade IN ({self.faculdades_placeholders})
                  )

            UNION

            SELECT DISTINCT
                co.num_func,
                d.mailbox,
                COALESCE(d.nome_social, d.nome_compl) AS nome_completo,
                d.cpf,
                co.curso
            FROM LY_COORDENACAO co
            INNER JOIN LY_CURSO cc
                ON cc.curso = co.curso
            INNER JOIN LY_DOCENTE d
                ON d.num_func = co.num_func
            WHERE cc.faculdade IN ({self.faculdades_placeholders})
        """

        params = (
            ANO_VIGENTE,
            *PERIODOS_VIGENTES,
            SITUACAO_TURMA_VALIDA,
            *FACULDADES_INCLUIDAS,
            *FACULDADES_INCLUIDAS,
        )

        with get_db_connection() as conn:
            self._diagnosticar_num_func(conn)
            cursor = conn.cursor()
            cursor.execute(query, params)
            rows = cursor.fetchall()

        # NDE é deliberadamente obtido fora da consulta principal porque a
        # tabela imp_nde_membros pertence ao banco Qstione, enquanto LY_DOCENTE
        # pertence ao Lyceum. Os registros são apenas adicionados à população;
        # a transformação atual continua responsável por deduplicar por NUM_FUNC.
        rows_nde = self._obter_nde_usuarios()
        if rows_nde:
            rows.extend(rows_nde)

        logger.info("CONSULTA FINAL: %d linhas retornadas", len(rows))
        debug_rows = [r for r in rows if str(r[0]).strip() == DEBUG_NUM_FUNC]
        logger.info("CONSULTA FINAL NUM_FUNC=%s: %d linhas", DEBUG_NUM_FUNC, len(debug_rows))
        for row in debug_rows:
            logger.info("CONSULTA FINAL NUM_FUNC=%s ROW=%s", DEBUG_NUM_FUNC, row)
        return rows


    def transformar_dados(self, dados_lyceum):
        """
        Monta usuários únicos por NUM_FUNC e resolve duplicidades.

        Regras:
        1. Agrupa inicialmente por matrícula.
        2. Ordena as matrículas da maior para a menor.
        3. codigoUsuario e emailUsuario devem ser únicos.
        4. Em caso de colisão em qualquer um desses campos,
        prevalece a maior matrícula.
        5. Comparações de código e e-mail ignoram maiúsculas/minúsculas.
        """

        registros = {}

        for num_func, email, nome, cpf, curso in dados_lyceum:
            if num_func is None:
                continue

            nf = str(num_func).strip()

            if not nf:
                continue

            if not validar_email(email):
                if nf == DEBUG_NUM_FUNC:
                    logger.warning(
                        "EXCLUÍDO NUM_FUNC=%s: email inválido (%r)",
                        nf, email
                    )
                continue

            if not validar_nome(nome):
                if nf == DEBUG_NUM_FUNC:
                    logger.warning(
                        "EXCLUÍDO NUM_FUNC=%s: nome inválido (%r)",
                        nf, nome
                    )
                continue

            email_final = converter_minusculas(email)[:100].strip()
            codigo_usuario = extrair_usuario_email(email)

            codigo_final = (
                codigo_usuario[:24].strip()
                if codigo_usuario else None
            )

            if nf not in registros:
                registros[nf] = {
                    'matriculaUsuario': nf[:20],
                    'codigoUsuario': codigo_final,
                    'emailUsuario': email_final,
                    'nomeUsuario': truncar_texto(nome, 64),
                }

        # Ordena numericamente quando a matrícula contém apenas números.
        # Para matrículas alfanuméricas, utiliza ordenação lexical.
        def chave_matricula(registro):
            matricula = registro['matriculaUsuario']

            if matricula.isdigit():
                return (1, int(matricula))

            return (0, matricula.casefold())

        candidatos = sorted(
            registros.values(),
            key=chave_matricula,
            reverse=True
        )

        codigos_utilizados = set()
        emails_utilizados = set()
        registros_validos = []

        duplicados_codigo = 0
        duplicados_email = 0

        for reg in candidatos:

            codigo = (
                reg['codigoUsuario'].strip().casefold()
                if reg['codigoUsuario'] else None
            )

            email = reg['emailUsuario'].strip().casefold()

            conflito_codigo = (
                codigo is not None
                and codigo in codigos_utilizados
            )

            conflito_email = email in emails_utilizados

            # Se qualquer identificador estiver duplicado,
            # o registro de menor matrícula será descartado.
            if conflito_codigo or conflito_email:

                if conflito_codigo:
                    duplicados_codigo += 1

                if conflito_email:
                    duplicados_email += 1

                logger.warning(
                    "USUÁRIO EXCLUÍDO POR DUPLICIDADE | "
                    "matricula=%s | codigo=%s | email=%s | "
                    "duplicidade_codigo=%s | duplicidade_email=%s",
                    reg['matriculaUsuario'],
                    reg['codigoUsuario'],
                    reg['emailUsuario'],
                    conflito_codigo,
                    conflito_email
                )

                continue

            registros_validos.append(reg)

            if codigo is not None:
                codigos_utilizados.add(codigo)

            emails_utilizados.add(email)

            logger.debug(
                "USUÁRIO APROVADO | matrícula=%s | código=%s | email=%s",
                reg['matriculaUsuario'],
                reg['codigoUsuario'],
                reg['emailUsuario']
            )

        logger.info("=" * 80)
        logger.info("RESULTADO DA DEDUPLICAÇÃO IMP-006")
        logger.info("Matrículas únicas encontradas: %d", len(registros))
        logger.info("Duplicidades de codigoUsuario: %d", duplicados_codigo)
        logger.info("Duplicidades de emailUsuario: %d", duplicados_email)
        logger.info("Usuários aprovados: %d", len(registros_validos))
        logger.info(
            "Usuários descartados: %d",
            len(registros) - len(registros_validos)
        )
        logger.info("=" * 80)

        return registros_validos


    def importar_para_qstione(self, dados_transformados):
        self._criar_tabela()
        inseridos = erros = 0

        try:
            with get_db_connection(database_name='qstione') as conn:
                conn.execute("DELETE FROM imp_006_usuarios")
                cursor = conn.cursor()

                for reg in dados_transformados:
                    try:
                        cursor.execute("""
                            INSERT INTO imp_006_usuarios
                            (matriculaUsuario, codigoUsuario, emailUsuario, nomeUsuario,
                             data_criacao, data_atualizacao)
                            VALUES (?, ?, ?, ?, GETDATE(), GETDATE())
                        """, (
                            reg['matriculaUsuario'],
                            reg['codigoUsuario'],
                            reg['emailUsuario'],
                            reg['nomeUsuario'],
                        ))
                        inseridos += 1
                    except Exception:
                        erros += 1
                        logger.exception("Erro ao importar matriculaUsuario=%s", reg['matriculaUsuario'])

                conn.commit()
        except Exception:
            logger.exception("Erro durante reconstrução da tabela")
            return {
                'total_inseridos': 0,
                'total_atualizados': 0,
                'total_erros': len(dados_transformados),
                'total_processados': len(dados_transformados),
            }

        return {
            'total_inseridos': inseridos,
            'total_atualizados': 0,
            'total_erros': erros,
            'total_processados': len(dados_transformados),
        }

    def executar_importacao(self):
        print("=" * 70)
        print("IMPORTAÇÃO: imp_006_usuarios")
        print("=" * 70)
        print(
            f"🎓 Docentes + coordenadores + NDE: ano={ANO_VIGENTE}, "
            f"períodos={PERIODOS_VIGENTES}, faculdades={FACULDADES_INCLUIDAS}"
        )
        print(f"🔎 Log detalhado: {LOG_FILE}")

        dados = self.obter_dados_lyceum()
        num_funcs = {str(row[0]).strip() for row in dados if row[0] is not None}
        print(f"📊 Registros de vínculos encontrados: {len(dados)}")
        print(f"👨‍🏫 NUM_FUNC únicos elegíveis: {len(num_funcs)}")
        print(f"🔎 NUM_FUNC {DEBUG_NUM_FUNC} na consulta final: {'SIM' if DEBUG_NUM_FUNC in num_funcs else 'NÃO'}")

        transformados = self.transformar_dados(dados)
        print(f"✅ Usuários únicos válidos: {len(transformados)}")

        resultado = self.importar_para_qstione(transformados)
        print(f"📈 Inseridos: {resultado['total_inseridos']} | Erros: {resultado['total_erros']}")
        logger.info("FIM imp_006_usuarios")
        return transformados


if __name__ == "__main__":
    ImportadorUsuarios().executar_importacao()
