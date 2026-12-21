import re
import keyring
import oracledb

import config
from database.base import DatabaseAdapter


SERVICE_NAME = "OracleDatabaseAssistant"


class OracleAdapter(DatabaseAdapter):

    def __init__(self):
        self.connection = None

    def connect(self):
        """Establish Oracle database connection."""

        if self.connection is not None:
            try:
                self.connection.ping()
                return self.connection
            except oracledb.Error:
                self.connection = None

        password = keyring.get_password(
            SERVICE_NAME,
            config.DB_USER
        )

        if not password:
            raise ValueError(
                "Oracle password not found in Windows Credential Manager."
            )

        dsn = oracledb.makedsn(
            config.DB_HOST,
            config.DB_PORT,
            service_name=config.DB_SERVICE
        )

        self.connection = oracledb.connect(
            user=config.DB_USER,
            password=password,
            dsn=dsn
        )

        return self.connection

    def close(self):
        """Close Oracle database connection."""

        if self.connection is not None:
            self.connection.close()
            self.connection = None

    def get_database_info(self) -> dict:

        with self.connect().cursor() as cursor:

            cursor.execute("""
                SELECT
                    SYS_CONTEXT('USERENV', 'DB_NAME'),
                    USER,
                    SYS_CONTEXT('USERENV', 'CURRENT_SCHEMA'),
                    SYSDATE
                FROM DUAL
            """)

            row = cursor.fetchone()

            return {
                "database_name": row[0],
                "session_user": row[1],
                "current_schema": row[2],
                "server_date": str(row[3])
            }

    def list_tables(self) -> list:

        with self.connect().cursor() as cursor:

            cursor.execute("""
                SELECT TABLE_NAME
                FROM USER_TABLES
                ORDER BY TABLE_NAME
            """)

            return [
                {"TABLE_NAME": row[0]}
                for row in cursor.fetchall()
            ]

    def list_views(self) -> list:

        with self.connect().cursor() as cursor:

            cursor.execute("""
                SELECT VIEW_NAME, TEXT_LENGTH
                FROM USER_VIEWS
                ORDER BY VIEW_NAME
            """)

            return [
                {
                    "VIEW_NAME": row[0],
                    "TEXT_LENGTH": row[1]
                }
                for row in cursor.fetchall()
            ]

    def get_table_structure(self, table_name: str) -> list:

        table_name = table_name.strip().upper()

        with self.connect().cursor() as cursor:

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

            return [
                {
                    "COLUMN_NAME": row[0],
                    "DATA_TYPE": row[1],
                    "DATA_LENGTH": row[2],
                    "DATA_PRECISION": row[3],
                    "DATA_SCALE": row[4],
                    "NULLABLE": row[5]
                }
                for row in cursor.fetchall()
            ]

    def get_table_relationships(self, table_name: str) -> list:

        table_name = table_name.strip().upper()

        with self.connect().cursor() as cursor:

            cursor.execute("""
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
                      fk.TABLE_NAME = :table_name
                      OR pk.TABLE_NAME = :table_name
                  )
                ORDER BY fk.TABLE_NAME, fk.CONSTRAINT_NAME, fkc.POSITION
            """, {"table_name": table_name})

            return [
                {
                    "CONSTRAINT_NAME": row[0],
                    "CHILD_TABLE": row[1],
                    "CHILD_COLUMN": row[2],
                    "PARENT_TABLE": row[3],
                    "PARENT_COLUMN": row[4],
                    "POSITION": row[5]
                }
                for row in cursor.fetchall()
            ]

    def search_schema(self, keyword: str) -> list:

        keywords = keyword.strip().upper().split()

        if not keywords:
            raise ValueError("Provide a search keyword.")

        conditions = []
        parameters = {}

        for index, word in enumerate(keywords):
            parameter = f"keyword_{index}"

            conditions.append(
                f"(TABLE_NAME LIKE :{parameter} "
                f"OR COLUMN_NAME LIKE :{parameter})"
            )

            parameters[parameter] = f"%{word}%"

        where_clause = " AND ".join(conditions)

        with self.connect().cursor() as cursor:

            cursor.execute(f"""
                SELECT
                    TABLE_NAME,
                    COLUMN_NAME,
                    DATA_TYPE
                FROM USER_TAB_COLUMNS
                WHERE {where_clause}
                ORDER BY TABLE_NAME, COLUMN_ID
                FETCH FIRST 100 ROWS ONLY
            """, parameters)

            return [
                {
                    "TABLE_NAME": row[0],
                    "COLUMN_NAME": row[1],
                    "DATA_TYPE": row[2]
                }
                for row in cursor.fetchall()
            ]

    def get_schema_context(self, table_names: list[str]) -> dict:

        if not table_names:
            raise ValueError("Provide at least one table or view name.")

        table_names = list(dict.fromkeys(
            name.strip().upper()
            for name in table_names
            if name and name.strip()
        ))

        if not table_names:
            raise ValueError("No valid object names provided.")

        if len(table_names) > 20:
            raise ValueError("Maximum 20 objects per request.")

        placeholders = []
        parameters = {}

        for index, name in enumerate(table_names):
            parameter = f"object_{index}"
            placeholders.append(f":{parameter}")
            parameters[parameter] = name

        in_clause = ", ".join(placeholders)

        with self.connect().cursor() as cursor:

            # Object types.
            cursor.execute(f"""
                SELECT OBJECT_NAME, OBJECT_TYPE
                FROM USER_OBJECTS
                WHERE OBJECT_NAME IN ({in_clause})
                  AND OBJECT_TYPE IN ('TABLE', 'VIEW')
            """, parameters)

            object_types = {
                row[0]: row[1]
                for row in cursor.fetchall()
            }

            missing = [
                name for name in table_names
                if name not in object_types
            ]

            if missing:
                raise ValueError(
                    "Objects not found: " + ", ".join(missing)
                )

            # Columns, primary keys and unique keys.
            cursor.execute(f"""
                SELECT
                    c.TABLE_NAME,
                    c.COLUMN_NAME,
                    c.DATA_TYPE,
                    c.DATA_LENGTH,
                    c.DATA_PRECISION,
                    c.DATA_SCALE,
                    c.NULLABLE,

                    CASE WHEN EXISTS (
                        SELECT 1
                        FROM USER_CONSTRAINTS pk
                        JOIN USER_CONS_COLUMNS pkc
                            ON pkc.CONSTRAINT_NAME = pk.CONSTRAINT_NAME
                           AND pkc.TABLE_NAME = pk.TABLE_NAME
                        WHERE pk.TABLE_NAME = c.TABLE_NAME
                          AND pk.CONSTRAINT_TYPE = 'P'
                          AND pkc.COLUMN_NAME = c.COLUMN_NAME
                    ) THEN 'YES' ELSE 'NO' END,

                    CASE WHEN EXISTS (
                        SELECT 1
                        FROM USER_CONSTRAINTS uc
                        JOIN USER_CONS_COLUMNS ucc
                            ON ucc.CONSTRAINT_NAME = uc.CONSTRAINT_NAME
                           AND ucc.TABLE_NAME = uc.TABLE_NAME
                        WHERE uc.TABLE_NAME = c.TABLE_NAME
                          AND uc.CONSTRAINT_TYPE = 'U'
                          AND ucc.COLUMN_NAME = c.COLUMN_NAME
                    ) THEN 'YES' ELSE 'NO' END

                FROM USER_TAB_COLUMNS c
                WHERE c.TABLE_NAME IN ({in_clause})
                ORDER BY c.TABLE_NAME, c.COLUMN_ID
            """, parameters)

            tables = {name: [] for name in table_names}

            for row in cursor.fetchall():
                tables[row[0]].append({
                    "column_name": row[1],
                    "data_type": row[2],
                    "data_length": row[3],
                    "data_precision": row[4],
                    "data_scale": row[5],
                    "nullable": row[6],
                    "primary_key": row[7],
                    "unique_key": row[8]
                })

            # Foreign-key relationships.
            cursor.execute(f"""
                SELECT
                    fk.CONSTRAINT_NAME,
                    fk.TABLE_NAME,
                    fkc.COLUMN_NAME,
                    pk.TABLE_NAME,
                    pkc.COLUMN_NAME,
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
                ORDER BY fk.TABLE_NAME, fk.CONSTRAINT_NAME, fkc.POSITION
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

            # View definitions.
            view_definitions = {}

            for name, object_type in object_types.items():

                if object_type == "VIEW":

                    cursor.execute("""
                        SELECT DBMS_METADATA.GET_DDL(
                            'VIEW', :view_name, USER
                        )
                        FROM DUAL
                    """, {"view_name": name})

                    result = cursor.fetchone()[0]

                    if result is not None and hasattr(result, "read"):
                        result = result.read()

                    view_definitions[name] = result

            return {
                "object_types": object_types,
                "tables": tables,
                "relationships": relationships,
                "view_definitions": view_definitions
            }

    def get_view_definition(self, view_name: str) -> dict:

        view_name = view_name.strip().upper()

        with self.connect().cursor() as cursor:

            cursor.execute("""
                SELECT DBMS_METADATA.GET_DDL(
                    'VIEW', :view_name, USER
                )
                FROM DUAL
            """, {"view_name": view_name})

            result = cursor.fetchone()

            if result is None:
                raise ValueError("View not found.")

            definition = result[0]

            if definition is not None and hasattr(definition, "read"):
                definition = definition.read()

            return {
                "view_name": view_name,
                "definition": definition
            }

    def execute_readonly_sql(self, sql: str) -> list:
        """
        Execute read-only SQL.

        Uses Oracle read-only transaction mode.
        """

        sql = sql.strip()

        if not re.match(r"^(SELECT|WITH)\b", sql, re.IGNORECASE):
            raise ValueError("Only SELECT and WITH queries are allowed.")

        forbidden = [
            ";", "--", "/*", "*/",
            "INSERT", "UPDATE", "DELETE",
            "MERGE", "DROP", "ALTER",
            "TRUNCATE", "CREATE", "GRANT",
            "REVOKE", "COMMIT", "ROLLBACK",
            "EXECUTE", "DBMS_", "UTL_"
        ]

        for keyword in forbidden:
            if keyword in sql.upper():
                raise ValueError(
                    f"Query contains a forbidden token: {keyword}"
                )

        if re.search(r"\bFOR\s+UPDATE\b", sql, re.IGNORECASE):
            raise ValueError("SELECT FOR UPDATE is not allowed.")

        connection = self.connect()

        try:
            connection.rollback()

            with connection.cursor() as cursor:

                cursor.execute("SET TRANSACTION READ ONLY")
                cursor.execute(sql)

                columns = [
                    description[0]
                    for description in cursor.description
                ]

                rows = cursor.fetchmany(1000)

                return [
                    dict(zip(columns, row))
                    for row in rows
                ]

        finally:
            connection.rollback()
