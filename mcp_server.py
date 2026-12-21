
import keyring
import oracledb
from mcp.server.fastmcp import FastMCP
import re
import config


# MCP server
mcp = FastMCP("Oracle Database Assistant")

# Credential Manager settings
SERVICE_NAME = "OracleDatabaseAssistant"


def get_db_connection():
    """Create an Oracle connection using the saved Windows credential."""

    password = keyring.get_password(
        SERVICE_NAME,
        config.DB_USER
    )

    if not password:
        raise RuntimeError(
            "Oracle password not found in Windows Credential Manager. "
            "Run setup_credentials.py first."
        )

    dsn = oracledb.makedsn(
        config.DB_HOST,
        config.DB_PORT,
        service_name=config.DB_SERVICE
    )

    return oracledb.connect(
        user=config.DB_USER,
        password=password,
        dsn=dsn
    )


@mcp.tool()
def get_database_info() -> dict:
    """Get Oracle database name, current user, schema, and server date."""

    with get_db_connection() as connection:
        with connection.cursor() as cursor:
            cursor.execute("""
                SELECT
                    SYS_CONTEXT('USERENV', 'DB_NAME') AS DATABASE_NAME,
                    SYS_CONTEXT('USERENV', 'SESSION_USER') AS SESSION_USER,
                    SYS_CONTEXT('USERENV', 'CURRENT_SCHEMA') AS CURRENT_SCHEMA,
                    SYSDATE AS SERVER_DATE
                FROM DUAL
            """)

            row = cursor.fetchone()
            columns = [column[0] for column in cursor.description]

            return dict(zip(columns, row))


@mcp.tool()
def list_tables() -> list:
    """List tables owned by the currently connected Oracle user."""

    with get_db_connection() as connection:
        with connection.cursor() as cursor:
            cursor.execute("""
                SELECT TABLE_NAME
                FROM USER_TABLES
                ORDER BY TABLE_NAME
            """)

            return [row[0] for row in cursor.fetchall()]

@mcp.tool()
def list_views() -> list[dict]:
    """List all views in the current Oracle schema."""

    with get_db_connection() as connection:
        with connection.cursor() as cursor:

            cursor.execute("""
                SELECT
                    VIEW_NAME,
                    TEXT_LENGTH
                FROM USER_VIEWS
                ORDER BY VIEW_NAME
            """)

            rows = cursor.fetchall()

            return [
                {
                    "VIEW_NAME": row[0],
                    "TEXT_LENGTH": row[1]
                }
                for row in rows
            ]

        @mcp.tool()
        def get_view_definition(view_name: str) -> dict:
            """Retrieve the SQL definition of a view in the current Oracle schema."""

            if not view_name or not view_name.strip():
                raise ValueError("Provide a view name.")

            view_name = view_name.strip().upper()

            with get_db_connection() as connection:
                with connection.cursor() as cursor:

                    # Verify that the view exists in the current schema.
                    cursor.execute(
                        """
                        SELECT COUNT(*)
                        FROM USER_VIEWS
                        WHERE VIEW_NAME = :view_name
                                   """, {"view_name": view_name}
                    )

                    if cursor.fetchone()[0] == 0:
                        raise ValueError(
                            f"View '{view_name}' was not found in the current schema."
                        )

                    # Retrieve the complete CREATE VIEW statement.
                    cursor.execute(
                        """
                        SELECT DBMS_METADATA.GET_DDL(
                                       'VIEW',
                                       :view_name,
                                       USER
                               )
                        FROM DUAL
                                   """, {"view_name": view_name}
                    )

                    result = cursor.fetchone()[0]

                    if result is not None and hasattr(result, "read"):
                        result = result.read()

                    return {
                        "view_name": view_name,
                        "definition": result
                    }


@mcp.tool()
def get_table_structure(table_name: str) -> list:
    """
    Get the column names, data types, lengths, precision,
    scale, and nullable status of an Oracle table.
    """

    table_name = table_name.strip().upper()

    if not table_name:
        raise ValueError("Table name cannot be empty.")

    with get_db_connection() as connection:
        with connection.cursor() as cursor:
            cursor.execute("""
                SELECT
                    COLUMN_NAME,
                    DATA_TYPE,
                    DATA_LENGTH,
                    DATA_PRECISION,
                    DATA_SCALE,
                    NULLABLE
                FROM USER_TAB_COLUMNS
                WHERE TABLE_NAME = :table_name
                ORDER BY COLUMN_ID
            """, {"table_name": table_name})

            columns = [column[0] for column in cursor.description]

            return [
                dict(zip(columns, row))
                for row in cursor.fetchall()
            ]



@mcp.tool()
def get_table_relationships(table_name: str) -> list:
    """
    Get foreign-key relationships where the specified table
    is either the child or parent table.
    Supports composite foreign keys.
    """

    table_name = table_name.strip().upper()

    if not table_name:
        raise ValueError("Table name cannot be empty.")

    with get_db_connection() as connection:
        with connection.cursor() as cursor:
            cursor.execute("""
                SELECT
                    fk.CONSTRAINT_NAME,
                    fk.TABLE_NAME AS CHILD_TABLE,
                    fkc.COLUMN_NAME AS CHILD_COLUMN,
                    pk.TABLE_NAME AS PARENT_TABLE,
                    pkc.COLUMN_NAME AS PARENT_COLUMN,
                    fk.STATUS,
                    fk.DELETE_RULE,
                    fkc.POSITION
                FROM USER_CONSTRAINTS fk
                JOIN USER_CONS_COLUMNS fkc
                    ON fkc.CONSTRAINT_NAME = fk.CONSTRAINT_NAME
                   AND fkc.TABLE_NAME = fk.TABLE_NAME
                JOIN USER_CONSTRAINTS pk
                    ON pk.CONSTRAINT_NAME = fk.R_CONSTRAINT_NAME
                JOIN USER_CONS_COLUMNS pkc
                    ON pkc.CONSTRAINT_NAME = pk.CONSTRAINT_NAME
                   AND pkc.TABLE_NAME = pk.TABLE_NAME
                   AND pkc.POSITION = fkc.POSITION
                WHERE fk.CONSTRAINT_TYPE = 'R'
                  AND (
                      fk.TABLE_NAME = :table_name
                      OR pk.TABLE_NAME = :table_name
                  )
                ORDER BY fk.TABLE_NAME, fk.CONSTRAINT_NAME, fkc.POSITION
            """, {"table_name": table_name})

            columns = [column[0] for column in cursor.description]

            return [
                dict(zip(columns, row))
                for row in cursor.fetchall()
            ]



@mcp.tool()
def search_schema(keyword: str) -> list:
    """
    Search Oracle table names and column names using keywords.
    Returns matching tables, columns, data types, and nullable status.
    """

    keyword = keyword.strip().upper()

    if not keyword:
        raise ValueError("Search keyword cannot be empty.")

    # Split the search text into individual words.
    terms = keyword.split()[:10]

    conditions = []
    parameters = {}

    for index, term in enumerate(terms):
        parameter_name = f"term_{index}"

        conditions.append(
            f"(TABLE_NAME LIKE :{parameter_name} "
            f"OR COLUMN_NAME LIKE :{parameter_name})"
        )

        parameters[parameter_name] = f"%{term}%"

    sql = f"""
        SELECT
            TABLE_NAME,
            COLUMN_NAME,
            DATA_TYPE,
            NULLABLE
        FROM USER_TAB_COLUMNS
        WHERE {" OR ".join(conditions)}
        ORDER BY TABLE_NAME, COLUMN_ID
        FETCH FIRST 100 ROWS ONLY
    """

    with get_db_connection() as connection:
        with connection.cursor() as cursor:
            cursor.execute(sql, parameters)

            columns = [column[0] for column in cursor.description]

            return [
                dict(zip(columns, row))
                for row in cursor.fetchall()
            ]


@mcp.tool()
def execute_readonly_sql(sql: str) -> dict:
    """
    Execute a restricted Oracle SELECT or WITH query.
    Returns at most 1000 rows.
    """

    sql = sql.strip()

    if not sql:
        raise ValueError("SQL query cannot be empty.")

    # Only SELECT and WITH statements are accepted.
    if not re.match(r"^(SELECT|WITH)\b", sql, re.IGNORECASE):
        raise ValueError("Only SELECT and WITH queries are allowed.")

    # Reject multiple statements and SQL comments.
    if ";" in sql:
        raise ValueError("Semicolons are not allowed.")

    if "--" in sql or "/*" in sql or "*/" in sql:
        raise ValueError("SQL comments are not allowed.")

    # Conservative restrictions for potentially unsafe operations.
    forbidden_words = [
        "INSERT", "UPDATE", "DELETE", "MERGE",
        "DROP", "ALTER", "CREATE", "TRUNCATE",
        "GRANT", "REVOKE", "COMMIT", "ROLLBACK",
        "SAVEPOINT", "EXECUTE", "CALL", "BEGIN",
        "DECLARE", "INTO"
    ]

    for word in forbidden_words:
        if re.search(rf"\b{word}\b", sql, re.IGNORECASE):
            raise ValueError(
                f"Query contains a restricted keyword: {word}"
            )

    if re.search(r"\bFOR\s+UPDATE\b", sql, re.IGNORECASE):
        raise ValueError("SELECT FOR UPDATE is not allowed.")

    # Restrict potentially dangerous Oracle package calls.
    if re.search(r"\b(DBMS_|UTL_|JAVA_)\w*", sql, re.IGNORECASE):
        raise ValueError("Oracle system package calls are not allowed.")

    with get_db_connection() as connection:

        with connection.cursor() as cursor:

            # Enforce read-only transaction at Oracle level.
            cursor.execute("SET TRANSACTION READ ONLY")

            cursor.arraysize = 1000
            cursor.execute(sql)

            column_names = [
                column[0]
                for column in cursor.description
            ]

            rows = cursor.fetchmany(1001)

            truncated = len(rows) > 1000
            rows = rows[:1000]

            # Convert Oracle values into JSON-friendly values.
            def convert_value(value):
                if value is None:
                    return None

                if isinstance(value, (str, int, float, bool)):
                    return value

                if hasattr(value, "isoformat"):
                    return value.isoformat()

                return str(value)

            result_rows = []

            for row in rows:
                result_rows.append({
                    column_names[index]: convert_value(value)
                    for index, value in enumerate(row)
                })

            return {
                "columns": column_names,
                "rows": result_rows,
                "row_count": len(result_rows),
                "truncated": truncated,
                "max_rows": 1000
            }





@mcp.tool()
def get_schema_context(table_names: list[str]) -> dict:
    """
    Get complete schema context for multiple Oracle tables and views.

    Includes object types, columns, primary keys, unique keys,
    foreign-key relationships, and view SQL definitions.
    """

    if not table_names:
        raise ValueError("Provide at least one table or view name.")

    # Normalize names and remove duplicates.
    table_names = list(dict.fromkeys(
        name.strip().upper()
        for name in table_names
        if name and name.strip()
    ))

    if not table_names:
        raise ValueError("No valid object names provided.")

    if len(table_names) > 20:
        raise ValueError("Maximum 20 objects per request.")

    # Create safe bind-variable placeholders.
    placeholders = []
    parameters = {}

    for index, table_name in enumerate(table_names):
        parameter_name = f"object_{index}"
        placeholders.append(f":{parameter_name}")
        parameters[parameter_name] = table_name

    in_clause = ", ".join(placeholders)

    with get_db_connection() as connection:
        with connection.cursor() as cursor:

            # --------------------------------------------------
            # 1. Get object types.
            # --------------------------------------------------

            cursor.execute(f"""
                SELECT
                    OBJECT_NAME,
                    OBJECT_TYPE
                FROM USER_OBJECTS
                WHERE OBJECT_NAME IN ({in_clause})
                  AND OBJECT_TYPE IN ('TABLE', 'VIEW')
            """, parameters)

            object_types = {
                row[0]: row[1]
                for row in cursor.fetchall()
            }

            missing_objects = [
                name
                for name in table_names
                if name not in object_types
            ]

            if missing_objects:
                raise ValueError(
                    "Objects not found in current schema: "
                    + ", ".join(missing_objects)
                )

            # --------------------------------------------------
            # 2. Get columns, primary keys and unique keys.
            # --------------------------------------------------

            cursor.execute(f"""
                SELECT
                    c.TABLE_NAME,
                    o.OBJECT_TYPE,
                    c.COLUMN_NAME,
                    c.DATA_TYPE,
                    c.DATA_LENGTH,
                    c.DATA_PRECISION,
                    c.DATA_SCALE,
                    c.NULLABLE,

                    CASE
                        WHEN EXISTS (
                            SELECT 1
                            FROM USER_CONSTRAINTS pk
                            JOIN USER_CONS_COLUMNS pkc
                                ON pkc.CONSTRAINT_NAME = pk.CONSTRAINT_NAME
                               AND pkc.TABLE_NAME = pk.TABLE_NAME
                            WHERE pk.TABLE_NAME = c.TABLE_NAME
                              AND pk.CONSTRAINT_TYPE = 'P'
                              AND pkc.COLUMN_NAME = c.COLUMN_NAME
                        )
                        THEN 'YES'
                        ELSE 'NO'
                    END AS PRIMARY_KEY,

                    CASE
                        WHEN EXISTS (
                            SELECT 1
                            FROM USER_CONSTRAINTS uc
                            JOIN USER_CONS_COLUMNS ucc
                                ON ucc.CONSTRAINT_NAME = uc.CONSTRAINT_NAME
                               AND ucc.TABLE_NAME = uc.TABLE_NAME
                            WHERE uc.TABLE_NAME = c.TABLE_NAME
                              AND uc.CONSTRAINT_TYPE = 'U'
                              AND ucc.COLUMN_NAME = c.COLUMN_NAME
                        )
                        THEN 'YES'
                        ELSE 'NO'
                    END AS UNIQUE_KEY

                FROM USER_TAB_COLUMNS c
                JOIN USER_OBJECTS o
                    ON o.OBJECT_NAME = c.TABLE_NAME
                   AND o.OBJECT_TYPE IN ('TABLE', 'VIEW')

                WHERE c.TABLE_NAME IN ({in_clause})
                ORDER BY c.TABLE_NAME, c.COLUMN_ID
            """, parameters)

            columns = cursor.fetchall()

            tables = {
                name: []
                for name in table_names
            }

            for row in columns:
                table_name = row[0]

                tables[table_name].append({
                    "column_name": row[2],
                    "data_type": row[3],
                    "data_length": row[4],
                    "data_precision": row[5],
                    "data_scale": row[6],
                    "nullable": row[7],
                    "primary_key": row[8],
                    "unique_key": row[9]
                })

            # --------------------------------------------------
            # 3. Get foreign-key relationships.
            # --------------------------------------------------

            cursor.execute(f"""
                SELECT
                    fk.CONSTRAINT_NAME,
                    fk.TABLE_NAME AS CHILD_TABLE,
                    fkc.COLUMN_NAME AS CHILD_COLUMN,
                    pk.TABLE_NAME AS PARENT_TABLE,
                    pkc.COLUMN_NAME AS PARENT_COLUMN,
                    fkc.POSITION
                FROM USER_CONSTRAINTS fk
                JOIN USER_CONS_COLUMNS fkc
                    ON fkc.CONSTRAINT_NAME = fk.CONSTRAINT_NAME
                   AND fkc.TABLE_NAME = fk.TABLE_NAME
                JOIN USER_CONSTRAINTS pk
                    ON pk.CONSTRAINT_NAME = fk.R_CONSTRAINT_NAME
                JOIN USER_CONS_COLUMNS pkc
                    ON pkc.CONSTRAINT_NAME = pk.CONSTRAINT_NAME
                   AND pkc.TABLE_NAME = pk.TABLE_NAME
                   AND pkc.POSITION = fkc.POSITION
                WHERE fk.CONSTRAINT_TYPE = 'R'
                  AND (
                      fk.TABLE_NAME IN ({in_clause})
                      OR pk.TABLE_NAME IN ({in_clause})
                  )
                ORDER BY
                    fk.TABLE_NAME,
                    fk.CONSTRAINT_NAME,
                    fkc.POSITION
            """, parameters)

            relationships = [
                {
                    "constraint_name": row[0],
                    "child_table": row[1],
                    "child_column": row[2],
                    "parent_table": row[3],
                    "parent_column": row[4],
                    "position": row[5]
                }
                for row in cursor.fetchall()
            ]

            # --------------------------------------------------
            # 4. Get SQL definitions for requested views.
            # --------------------------------------------------

            view_definitions = {}

            for object_name, object_type in object_types.items():

                if object_type == "VIEW":

                    cursor.execute("""
                        SELECT DBMS_METADATA.GET_DDL(
                            'VIEW',
                            :view_name,
                            USER
                        )
                        FROM DUAL
                    """, {"view_name": object_name})

                    result = cursor.fetchone()[0]

                    if result is not None and hasattr(result, "read"):
                        result = result.read()

                    view_definitions[object_name] = result

            # --------------------------------------------------
            # 5. Return complete schema context.
            # --------------------------------------------------

            return {
                "object_types": object_types,
                "tables": tables,
                "relationships": relationships,
                "view_definitions": view_definitions
            }







if __name__ == "__main__":
    mcp.run()
