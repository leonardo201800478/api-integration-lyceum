"""Persistência dos cursos utilizados pela integração com o LXP.

A camada recebe dados já preparados pelo exportador. Cursos acadêmicos devem
ter sua origem validada nas regras do Lyceum; exceções exclusivas do LXP,
como o curso 998, podem ser persistidas sem correspondência acadêmica.
"""

from contextlib import nullcontext
from typing import Any

from core.database import get_db_connection
from core.logger import logger


_SCHEMA = "dbo"
_TABLE = f"{_SCHEMA}.lxp_course"

_CREATE_TABLE_SQL = f"""
IF OBJECT_ID(N'{_TABLE}', N'U') IS NULL
BEGIN
    CREATE TABLE {_TABLE} (
        id INT IDENTITY(1,1) PRIMARY KEY,
        name NVARCHAR(150) NOT NULL,
        externalId NVARCHAR(50) NOT NULL UNIQUE,
        isActive BIT NOT NULL,
        externalTeachingModalityId NVARCHAR(50) NOT NULL,
        externalEducationLevelId NVARCHAR(50) NOT NULL,
        courseTypeId NVARCHAR(15) NULL,
        created_at DATETIME NOT NULL DEFAULT GETDATE(),
        updated_at DATETIME NOT NULL DEFAULT GETDATE()
    );
END;
"""


def _connection_scope(conn=None):
    """Retorna o gerenciador da conexão LXP ou reutiliza a conexão recebida.

    Quando a conexão é criada aqui, get_db_connection controla COMMIT,
    ROLLBACK e fechamento. Quando é fornecida pelo chamador, esta camada
    não confirma nem encerra a transação externa.
    """
    return get_db_connection("lxp") if conn is None else nullcontext(conn)


def _validar_curso(curso_data: dict[str, Any]) -> tuple:
    """Valida e organiza os campos do curso na ordem esperada pelo SQL.

    courseTypeId é opcional porque a coluna correspondente aceita NULL.
    Retorna uma tupla de valores pronta para parametrização SQL.
    """
    if not isinstance(curso_data, dict):
        raise TypeError("curso_data deve ser um dicionário.")

    obrigatorios = (
        "name",
        "externalId",
        "isActive",
        "externalTeachingModalityId",
        "externalEducationLevelId",
    )
    ausentes = [campo for campo in obrigatorios if campo not in curso_data]
    if ausentes:
        raise ValueError(
            "Campos obrigatórios ausentes em curso_data: "
            + ", ".join(ausentes)
        )

    texto = {}
    limites = {
        "name": 150,
        "externalId": 50,
        "externalTeachingModalityId": 50,
        "externalEducationLevelId": 50,
    }
    for campo, limite in limites.items():
        valor = curso_data[campo]
        if valor is None:
            raise ValueError(f"O campo {campo} não pode ser nulo.")
        valor = str(valor).strip()
        if not valor:
            raise ValueError(f"O campo {campo} não pode ser vazio.")
        if len(valor) > limite:
            raise ValueError(
                f"O campo {campo} excede o limite de {limite} caracteres."
            )
        texto[campo] = valor

    ativo = curso_data["isActive"]
    if not isinstance(ativo, bool):
        raise TypeError("isActive deve ser booleano (True ou False).")

    tipo = curso_data.get("courseTypeId")
    if tipo is not None:
        tipo = str(tipo).strip() or None
        if tipo is not None and len(tipo) > 15:
            raise ValueError("courseTypeId excede o limite de 15 caracteres.")

    return (
        texto["name"],
        texto["externalId"],
        ativo,
        texto["externalTeachingModalityId"],
        texto["externalEducationLevelId"],
        tipo,
    )


def criar_tabela_course(conn=None) -> None:
    """Cria dbo.lxp_course caso ainda não exista.

    Parameters:
        conn: conexão SQL Server opcional. Se omitida, abre conexão com o
              banco LXP e deixa o controle transacional para core.database.
    """
    with _connection_scope(conn) as conexao:
        cursor = conexao.cursor()
        try:
            cursor.execute(_CREATE_TABLE_SQL)
        finally:
            cursor.close()

    logger.info("Tabela dbo.lxp_course verificada/criada com sucesso.")


def upsert_course(conn, curso_data: dict[str, Any]) -> None:
    """Insere ou atualiza um curso usando externalId como chave natural.

    A conexão é obrigatória para manter compatibilidade com a assinatura
    anterior. Se conn for None, uma conexão LXP será criada internamente.
    A transação de uma conexão externa permanece sob responsabilidade do
    chamador.

    O curso 998, exclusivo do LXP, é aceito normalmente: a validação aqui
    verifica o contrato da tabela, não a existência do curso no Lyceum.
    """
    name, external_id, ativo, modalidade, nivel, tipo = _validar_curso(
        curso_data
    )

    upsert_sql = f"""
    MERGE {_TABLE} WITH (HOLDLOCK) AS target
    USING (SELECT ? AS externalId) AS source
       ON target.externalId = source.externalId
    WHEN MATCHED THEN
        UPDATE SET
            name = ?,
            isActive = ?,
            externalTeachingModalityId = ?,
            externalEducationLevelId = ?,
            courseTypeId = ?,
            updated_at = GETDATE()
    WHEN NOT MATCHED THEN
        INSERT (
            name, externalId, isActive, externalTeachingModalityId,
            externalEducationLevelId, courseTypeId
        )
        VALUES (?, ?, ?, ?, ?, ?);
    """

    params = (
        external_id,
        name,
        ativo,
        modalidade,
        nivel,
        tipo,
        name,
        external_id,
        ativo,
        modalidade,
        nivel,
        tipo,
    )

    with _connection_scope(conn) as conexao:
        cursor = conexao.cursor()
        try:
            cursor.execute(upsert_sql, params)
        finally:
            cursor.close()

    logger.info("Upsert concluído para curso externalId=%s", external_id)


def listar_cursos(conn=None) -> list:
    """Retorna os cursos ativos, sem depender da ordem física das colunas."""
    query = f"""
        SELECT
            id,
            name,
            externalId,
            isActive,
            externalTeachingModalityId,
            externalEducationLevelId,
            courseTypeId,
            created_at,
            updated_at
        FROM {_TABLE}
        WHERE isActive = 1
        ORDER BY name, externalId;
    """

    with _connection_scope(conn) as conexao:
        cursor = conexao.cursor()
        try:
            cursor.execute(query)
            return cursor.fetchall()
        finally:
            cursor.close()
