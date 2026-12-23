from logging.handlers import RotatingFileHandler

import logging
import time

import uuid

import re
import keyring
import oracledb
import threading
import base64

from functools import wraps

import config
from database.base import DatabaseAdapter

import sqlglot
from sqlglot import exp

# SQL execution audit logger with automatic rotation
sql_logger = logging.getLogger("OracleSQLAudit")

sql_logger.setLevel(logging.INFO)
sql_logger.propagate = False

# Prevent duplicate handlers.
if not sql_logger.handlers:

    audit_handler = RotatingFileHandler(
        filename="oracle_sql_audit.log",
        maxBytes=20 * 1024 * 1024,  # 20 MB
        backupCount=5,
        encoding="utf-8"
    )

    audit_formatter = logging.Formatter(
        "%(asctime)s | %(levelname)s | %(message)s"
    )

    audit_handler.setFormatter(audit_formatter)
    sql_logger.addHandler(audit_handler)

def with_pooled_connection(method):
    """
    Acquire a connection from the Oracle pool for each operation.
    Always release the connection after the operation finishes.
    """

    @wraps(method)
    def wrapper(self, *args, **kwargs):

        connection = None
        pool = None

        try:
            pool = self._get_pool()
            connection = pool.acquire()

            # Set Oracle database call timeout to 240 seconds.
            connection.call_timeout = 240000

            self._local.connection = connection

            return method(self, *args, **kwargs)

        except oracledb.DatabaseError as error:

            error_details = error.args[0] if error.args else error

            raise RuntimeError(
                f"Oracle database operation failed: {error_details}"
            ) from error


        finally:

            self._local.connection = None

            if connection is not None and pool is not None:

                try:

                    # Reset timeout before returning connection to pool.

                    connection.call_timeout = 0

                    pool.release(connection)


                except oracledb.DatabaseError as error:

                    print(f"Warning: Failed to release Oracle connection: {error}")

    return wrapper


SERVICE_NAME = "OracleDatabaseAssistant"


class OracleAdapter(DatabaseAdapter):

    def __init__(self):
        self.pool = None
        self._local = threading.local()
        self._pool_lock = threading.Lock()

        # SQL execution statistics
        self._stats_lock = threading.Lock()

        self._sql_stats = {
            "total_executions": 0,
            "successful_executions": 0,
            "failed_executions": 0,
            "total_execution_time_ms": 0.0,
            "slowest_execution_ms": 0.0,
            "fastest_execution_ms": 0.0,
            "last_execution_time_ms": 0.0,
            "total_rows_returned": 0
        }

        # SQL execution history
        self._history_lock = threading.Lock()
        self._sql_execution_history = []
        self._max_history_records = 500



    def _get_pool(self):
        """
        Create the Oracle connection pool safely.

        The lock ensures that only one thread can initialize
        the pool at a time.
        """

        if self.pool is None:

            with self._pool_lock:

                # Check again after acquiring the lock.
                if self.pool is None:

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

                    self.pool = oracledb.create_pool(
                        user=config.DB_USER,
                        password=password,
                        dsn=dsn,
                        min=1,
                        max=5,
                        increment=1
                    )

        return self.pool

    def connect(self):
        """
        Return the connection acquired for the current operation.
        """

        connection = getattr(
            self._local,
            "connection",
            None
        )

        if connection is None:
            raise RuntimeError(
                "No active database connection. "
                "Use a decorated adapter method."
            )

        return connection

    def close(self):
        """Close the Oracle connection pool."""

        if self.pool is not None:
            self.pool.close(force=True)
            self.pool = None




    def list_schemas(self) -> list:
        """
        List schemas accessible to the connected database user.
        """
        raise NotImplementedError(
            "Schema discovery is not supported by this adapter."
        )

    def list_schema_objects(self, schema_name: str) -> list:
        """
        List database objects accessible in a specified schema.
        """
        raise NotImplementedError(
            "Schema object discovery is not supported by this adapter."
        )

    def _convert_oracle_value(self, value):
        """
        Convert Oracle-specific values into JSON-compatible Python values.
        """

        if isinstance(value, oracledb.LOB):

            lob_data = value.read()

            if isinstance(lob_data, bytes):
                return {
                    "type": "BLOB",
                    "encoding": "base64",
                    "data": base64.b64encode(lob_data).decode("ascii")
                }

            return lob_data

        return value




    @with_pooled_connection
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

    @with_pooled_connection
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

    @with_pooled_connection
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


    @with_pooled_connection
    def list_schemas(self) -> list:
        """
        List schemas containing objects accessible to the
        connected Oracle user.
        """

        with self.connect().cursor() as cursor:

            cursor.execute("""
                SELECT
                    OWNER,
                    COUNT(*) AS OBJECT_COUNT
                FROM ALL_OBJECTS
                GROUP BY OWNER
                ORDER BY OWNER
            """)

            return [
                {
                    "SCHEMA_NAME": row[0],
                    "OBJECT_COUNT": row[1]
                }
                for row in cursor.fetchall()
            ]

    @with_pooled_connection
    def list_schema_objects(self, schema_name: str) -> list:
        """
        List database objects accessible in a specified schema.
        """

        if not isinstance(schema_name, str) or not schema_name.strip():
            raise ValueError("Provide a valid schema name.")

        schema_name = schema_name.strip().upper()

        with self.connect().cursor() as cursor:

            cursor.execute("""
                SELECT
                    OWNER,
                    OBJECT_NAME,
                    OBJECT_TYPE,
                    STATUS
                FROM ALL_OBJECTS
                WHERE OWNER = :schema_name
                ORDER BY OBJECT_TYPE, OBJECT_NAME
            """, {
                "schema_name": schema_name
            })

            return [
                {
                    "OWNER": row[0],
                    "OBJECT_NAME": row[1],
                    "OBJECT_TYPE": row[2],
                    "STATUS": row[3]
                }
                for row in cursor.fetchall()
            ]


    @with_pooled_connection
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

    @with_pooled_connection
    def list_schema_tables(self, schema_name: str) -> list:
        """
        List tables accessible in a specified Oracle schema.
        """

        if not isinstance(schema_name, str) or not schema_name.strip():
            raise ValueError("Provide a valid schema name.")

        schema_name = schema_name.strip().upper()

        with self.connect().cursor() as cursor:

            cursor.execute("""
                SELECT
                    OWNER,
                    TABLE_NAME,
                    TABLESPACE_NAME,
                    NUM_ROWS,
                    LAST_ANALYZED,
                    TEMPORARY,
                    PARTITIONED
                FROM ALL_TABLES
                WHERE OWNER = :schema_name
                ORDER BY TABLE_NAME
            """, {
                "schema_name": schema_name
            })

            return [
                {
                    "OWNER": row[0],
                    "TABLE_NAME": row[1],
                    "TABLESPACE_NAME": row[2],
                    "NUM_ROWS": row[3],
                    "LAST_ANALYZED": self._convert_oracle_value(row[4]),
                    "TEMPORARY": row[5],
                    "PARTITIONED": row[6]
                }
                for row in cursor.fetchall()
            ]

    @with_pooled_connection
    def get_schema_table_structure(
        self,
        schema_name: str,
        table_name: str
    ) -> list:
        """
        Retrieve detailed column metadata from an accessible
        Oracle table in any specified schema.
        """

        if not isinstance(schema_name, str) or not schema_name.strip():
            raise ValueError("Provide a valid schema name.")

        if not isinstance(table_name, str) or not table_name.strip():
            raise ValueError("Provide a valid table name.")

        schema_name = schema_name.strip().upper()
        table_name = table_name.strip().upper()

        with self.connect().cursor() as cursor:

            cursor.execute("""
                SELECT
                    OWNER,
                    TABLE_NAME,
                    COLUMN_ID,
                    COLUMN_NAME,
                    DATA_TYPE,
                    DATA_LENGTH,
                    CHAR_LENGTH,
                    CHAR_USED,
                    DATA_PRECISION,
                    DATA_SCALE,
                    NULLABLE,
                    HIDDEN_COLUMN,
                    VIRTUAL_COLUMN
                FROM ALL_TAB_COLS
                WHERE OWNER = :schema_name
                  AND TABLE_NAME = :table_name
                ORDER BY COLUMN_ID NULLS LAST
            """, {
                "schema_name": schema_name,
                "table_name": table_name
            })

            return [
                {
                    "OWNER": row[0],
                    "TABLE_NAME": row[1],
                    "COLUMN_ID": row[2],
                    "COLUMN_NAME": row[3],
                    "DATA_TYPE": row[4],
                    "DATA_LENGTH": row[5],
                    "CHAR_LENGTH": row[6],
                    "CHAR_USED": row[7],
                    "DATA_PRECISION": row[8],
                    "DATA_SCALE": row[9],
                    "NULLABLE": row[10],
                    "HIDDEN_COLUMN": row[11],
                    "VIRTUAL_COLUMN": row[12]
                }
                for row in cursor.fetchall()
            ]



    @with_pooled_connection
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


    @with_pooled_connection
    def get_schema_table_relationships(
        self,
        schema_name: str,
        table_name: str
    ) -> list:
        """
        Retrieve foreign-key relationships involving a table
        across accessible Oracle schemas.

        Supports parent and child relationships,
        including composite foreign keys.
        """

        if not isinstance(schema_name, str) or not schema_name.strip():
            raise ValueError("Provide a valid schema name.")

        if not isinstance(table_name, str) or not table_name.strip():
            raise ValueError("Provide a valid table name.")

        schema_name = schema_name.strip().upper()
        table_name = table_name.strip().upper()

        with self.connect().cursor() as cursor:

            cursor.execute("""
                SELECT
                    fk.OWNER AS CHILD_OWNER,
                    fk.CONSTRAINT_NAME,
                    fk.TABLE_NAME AS CHILD_TABLE,
                    fkc.COLUMN_NAME AS CHILD_COLUMN,

                    pk.OWNER AS PARENT_OWNER,
                    pk.TABLE_NAME AS PARENT_TABLE,
                    pkc.COLUMN_NAME AS PARENT_COLUMN,

                    fkc.POSITION,

                    CASE
                        WHEN fk.OWNER = :schema_name
                         AND fk.TABLE_NAME = :table_name
                        THEN 'CHILD'
                        ELSE 'PARENT'
                    END AS RELATIONSHIP_DIRECTION,

                    fk.STATUS,
                    fk.VALIDATED,
                    fk.DELETE_RULE

                FROM ALL_CONSTRAINTS fk

                JOIN ALL_CONS_COLUMNS fkc
                    ON fkc.OWNER = fk.OWNER
                   AND fkc.CONSTRAINT_NAME = fk.CONSTRAINT_NAME
                   AND fkc.TABLE_NAME = fk.TABLE_NAME

                JOIN ALL_CONSTRAINTS pk
                    ON pk.OWNER = fk.R_OWNER
                   AND pk.CONSTRAINT_NAME = fk.R_CONSTRAINT_NAME

                JOIN ALL_CONS_COLUMNS pkc
                    ON pkc.OWNER = pk.OWNER
                   AND pkc.CONSTRAINT_NAME = pk.CONSTRAINT_NAME
                   AND pkc.TABLE_NAME = pk.TABLE_NAME
                   AND pkc.POSITION = fkc.POSITION

                WHERE fk.CONSTRAINT_TYPE = 'R'
                  AND (
                      (
                          fk.OWNER = :schema_name
                          AND fk.TABLE_NAME = :table_name
                      )
                      OR
                      (
                          pk.OWNER = :schema_name
                          AND pk.TABLE_NAME = :table_name
                      )
                  )

                ORDER BY
                    fk.OWNER,
                    fk.TABLE_NAME,
                    fk.CONSTRAINT_NAME,
                    fkc.POSITION

            """, {
                "schema_name": schema_name,
                "table_name": table_name
            })

            relationship_map = {}

            for row in cursor.fetchall():

                key = (
                    row[0],
                    row[1]
                )

                if key not in relationship_map:

                    relationship_map[key] = {
                        "CHILD_OWNER": row[0],
                        "CONSTRAINT_NAME": row[1],
                        "CHILD_TABLE": row[2],
                        "CHILD_COLUMNS": [],
                        "PARENT_OWNER": row[4],
                        "PARENT_TABLE": row[5],
                        "PARENT_COLUMNS": [],
                        "RELATIONSHIP_DIRECTION": row[8],
                        "STATUS": row[9],
                        "VALIDATED": row[10],
                        "DELETE_RULE": row[11]
                    }

                relationship = relationship_map[key]

                relationship["CHILD_COLUMNS"].append({
                    "COLUMN_NAME": row[3],
                    "POSITION": row[7]
                })

                relationship["PARENT_COLUMNS"].append({
                    "COLUMN_NAME": row[6],
                    "POSITION": row[7]
                })

            return list(relationship_map.values())



    @with_pooled_connection
    def get_schema_table_constraints(
        self,
        schema_name: str,
        table_name: str
    ) -> list:
        """
        Retrieve complete Oracle constraint metadata
        for a table in an accessible schema.
        """

        if not isinstance(schema_name, str) or not schema_name.strip():
            raise ValueError("Provide a valid schema name.")

        if not isinstance(table_name, str) or not table_name.strip():
            raise ValueError("Provide a valid table name.")

        schema_name = schema_name.strip().upper()
        table_name = table_name.strip().upper()

        with self.connect().cursor() as cursor:

            cursor.execute("""
                SELECT
                    c.OWNER,
                    c.CONSTRAINT_NAME,
                    c.CONSTRAINT_TYPE,
                    c.TABLE_NAME,
                    cc.COLUMN_NAME,
                    cc.POSITION,
                    c.R_OWNER,
                    rc.TABLE_NAME AS REFERENCED_TABLE,
                    rcc.COLUMN_NAME AS REFERENCED_COLUMN,
                    c.STATUS,
                    c.VALIDATED,
                    c.DEFERRABLE,
                    c.DEFERRED,
                    c.DELETE_RULE,
                    c.SEARCH_CONDITION
                FROM ALL_CONSTRAINTS c

                LEFT JOIN ALL_CONS_COLUMNS cc
                    ON cc.OWNER = c.OWNER
                   AND cc.CONSTRAINT_NAME = c.CONSTRAINT_NAME
                   AND cc.TABLE_NAME = c.TABLE_NAME

                LEFT JOIN ALL_CONSTRAINTS rc
                    ON rc.OWNER = c.R_OWNER
                   AND rc.CONSTRAINT_NAME = c.R_CONSTRAINT_NAME

                LEFT JOIN ALL_CONS_COLUMNS rcc
                    ON rcc.OWNER = rc.OWNER
                   AND rcc.CONSTRAINT_NAME = rc.CONSTRAINT_NAME
                   AND rcc.TABLE_NAME = rc.TABLE_NAME
                   AND rcc.POSITION = cc.POSITION

                WHERE c.OWNER = :schema_name
                  AND c.TABLE_NAME = :table_name
                  AND c.CONSTRAINT_TYPE IN ('P', 'R', 'U', 'C')

                ORDER BY
                    c.CONSTRAINT_NAME,
                    cc.POSITION
            """, {
                "schema_name": schema_name,
                "table_name": table_name
            })

            constraint_map = {}

            constraint_type_names = {
                "P": "PRIMARY KEY",
                "R": "FOREIGN KEY",
                "U": "UNIQUE",
                "C": "CHECK"
            }

            for row in cursor.fetchall():

                constraint_name = row[1]

                if constraint_name not in constraint_map:

                    search_condition = row[14]

                    if hasattr(search_condition, "read"):
                        search_condition = search_condition.read()

                    constraint_map[constraint_name] = {
                        "OWNER": row[0],
                        "CONSTRAINT_NAME": constraint_name,
                        "CONSTRAINT_TYPE": constraint_type_names[row[2]],
                        "TABLE_NAME": row[3],
                        "COLUMNS": [],
                        "REFERENCED_OWNER": row[6],
                        "REFERENCED_TABLE": row[7],
                        "REFERENCED_COLUMNS": [],
                        "STATUS": row[9],
                        "VALIDATED": row[10],
                        "DEFERRABLE": row[11],
                        "DEFERRED": row[12],
                        "DELETE_RULE": row[13],
                        "SEARCH_CONDITION": search_condition
                    }

                constraint = constraint_map[constraint_name]

                if row[4] is not None:
                    constraint["COLUMNS"].append({
                        "COLUMN_NAME": row[4],
                        "POSITION": row[5]
                    })

                if row[8] is not None:
                    constraint["REFERENCED_COLUMNS"].append({
                        "COLUMN_NAME": row[8],
                        "POSITION": row[5]
                    })

            return list(constraint_map.values())


    @with_pooled_connection
    def get_schema_table_indexes(
        self,
        schema_name: str,
        table_name: str
    ) -> list:
        """
        Retrieve complete index metadata for a table
        in an accessible Oracle schema.

        Supports composite indexes and indexed-column ordering.
        """

        if not isinstance(schema_name, str) or not schema_name.strip():
            raise ValueError("Provide a valid schema name.")

        if not isinstance(table_name, str) or not table_name.strip():
            raise ValueError("Provide a valid table name.")

        schema_name = schema_name.strip().upper()
        table_name = table_name.strip().upper()

        with self.connect().cursor() as cursor:

            cursor.execute("""
                SELECT
                    i.OWNER,
                    i.INDEX_NAME,
                    i.INDEX_TYPE,
                    i.TABLE_OWNER,
                    i.TABLE_NAME,
                    i.UNIQUENESS,
                    i.STATUS,
                    i.VISIBILITY,
                    i.PARTITIONED,
                    i.TABLESPACE_NAME,
                    ic.COLUMN_NAME,
                    ic.COLUMN_POSITION,
                    ic.DESCEND
                FROM ALL_INDEXES i

                LEFT JOIN ALL_IND_COLUMNS ic
                    ON ic.INDEX_OWNER = i.OWNER
                   AND ic.INDEX_NAME = i.INDEX_NAME
                   AND ic.TABLE_OWNER = i.TABLE_OWNER
                   AND ic.TABLE_NAME = i.TABLE_NAME

                WHERE i.TABLE_OWNER = :schema_name
                  AND i.TABLE_NAME = :table_name

                ORDER BY
                    i.INDEX_NAME,
                    ic.COLUMN_POSITION
            """, {
                "schema_name": schema_name,
                "table_name": table_name
            })

            index_map = {}

            for row in cursor.fetchall():

                index_name = row[1]

                if index_name not in index_map:

                    index_map[index_name] = {
                        "INDEX_OWNER": row[0],
                        "INDEX_NAME": index_name,
                        "INDEX_TYPE": row[2],
                        "TABLE_OWNER": row[3],
                        "TABLE_NAME": row[4],
                        "UNIQUENESS": row[5],
                        "STATUS": row[6],
                        "VISIBILITY": row[7],
                        "PARTITIONED": row[8],
                        "TABLESPACE_NAME": row[9],
                        "COLUMNS": []
                    }

                if row[10] is not None:

                    index_map[index_name]["COLUMNS"].append({
                        "COLUMN_NAME": row[10],
                        "COLUMN_POSITION": row[11],
                        "ORDER": row[12]
                    })

            return list(index_map.values())


    @with_pooled_connection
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

    @with_pooled_connection
    def get_schema_context(self, table_names: list[str]) -> dict:
        """
        Retrieve live Oracle schema metadata for selected tables and views.

        Includes:
        - Object types
        - Column definitions
        - Primary key and unique constraint membership
        - Complete constraint definitions
        - Grouped foreign-key relationships
        - View definitions
        """

        if not table_names:
            raise ValueError("Provide at least one table or view name.")

        table_names = list(
            dict.fromkeys(
                name.strip().upper()
                    for name in table_names
                    if name and name.strip()
            )
        )

        if not table_names:
            raise ValueError("No valid object names provided.")

        if len(table_names) > 20:
            raise ValueError("Maximum 20 objects per request.")

        # Build safe bind-variable placeholders.
        placeholders = []
        parameters = {}

        for index, name in enumerate(table_names):
            parameter = f"object_{index}"
            placeholders.append(f":{parameter}")
            parameters[parameter] = name

        in_clause = ", ".join(placeholders)

        with self.connect().cursor() as cursor:

            # --------------------------------------------------
            # 1. Retrieve object types.
            # --------------------------------------------------
            cursor.execute(
                f"""
                SELECT OBJECT_NAME, OBJECT_TYPE
                FROM USER_OBJECTS
                WHERE OBJECT_NAME IN ({in_clause})
                  AND OBJECT_TYPE IN ('TABLE', 'VIEW')
            """, parameters
            )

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

            # --------------------------------------------------
            # 2. Retrieve column definitions.
            # --------------------------------------------------
            cursor.execute(
                f"""
                SELECT
                    TABLE_NAME,
                    COLUMN_NAME,
                    DATA_TYPE,
                    DATA_LENGTH,
                    DATA_PRECISION,
                    DATA_SCALE,
                    NULLABLE
                FROM USER_TAB_COLUMNS
                WHERE TABLE_NAME IN ({in_clause})
                ORDER BY TABLE_NAME, COLUMN_ID
            """, parameters
            )

            tables = {
                name: []
                for name in table_names
            }

            for row in cursor.fetchall():
                tables[row[0]].append({
                    "column_name": row[1],
                    "data_type": row[2],
                    "data_length": row[3],
                    "data_precision": row[4],
                    "data_scale": row[5],
                    "nullable": row[6],
                    "primary_key": "NO",
                    "unique_key": "NO"
                })

            # --------------------------------------------------
            # 3. Retrieve complete constraints.
            #
            # P = Primary Key
            # U = Unique
            # R = Foreign Key
            #
            # Each constraint is returned as one grouped object.
            # --------------------------------------------------
            cursor.execute(
                f"""
                SELECT
                    c.CONSTRAINT_NAME,
                    c.TABLE_NAME,
                    c.CONSTRAINT_TYPE,
                    cc.COLUMN_NAME,
                    cc.POSITION,
                    rc.TABLE_NAME AS REFERENCED_TABLE,
                    rcc.COLUMN_NAME AS REFERENCED_COLUMN

                FROM USER_CONSTRAINTS c

                JOIN USER_CONS_COLUMNS cc
                    ON cc.CONSTRAINT_NAME = c.CONSTRAINT_NAME
                   AND cc.TABLE_NAME = c.TABLE_NAME

                LEFT JOIN USER_CONSTRAINTS rc
                    ON c.CONSTRAINT_TYPE = 'R'
                   AND rc.CONSTRAINT_NAME = c.R_CONSTRAINT_NAME

                LEFT JOIN USER_CONS_COLUMNS rcc
                    ON rcc.CONSTRAINT_NAME = rc.CONSTRAINT_NAME
                   AND rcc.TABLE_NAME = rc.TABLE_NAME
                   AND rcc.POSITION = cc.POSITION

                WHERE c.CONSTRAINT_TYPE IN ('P', 'U', 'R')
                  AND (
                      c.TABLE_NAME IN ({in_clause})
                  )

                ORDER BY
                    c.TABLE_NAME,
                    c.CONSTRAINT_NAME,
                    cc.POSITION
            """, parameters
            )

            constraint_map = {}

            constraint_type_names = {
                "P": "PRIMARY KEY",
                "U": "UNIQUE",
                "R": "FOREIGN KEY"
            }

            for row in cursor.fetchall():

                constraint_name = row[0]
                table_name = row[1]
                constraint_type = row[2]
                column_name = row[3]
                position = row[4]
                referenced_table = row[5]
                referenced_column = row[6]

                key = (table_name, constraint_name)

                if key not in constraint_map:
                    constraint_map[key] = {
                        "constraint_name": constraint_name,
                        "constraint_type": constraint_type_names[
                            constraint_type
                        ],
                        "table_name": table_name,
                        "columns": [],
                        "referenced_table": referenced_table,
                        "referenced_columns": []
                    }

                constraint = constraint_map[key]

                constraint["columns"].append({
                    "column_name": column_name,
                    "position": position
                })

                if constraint_type == "R":
                    constraint["referenced_columns"].append({
                        "column_name": referenced_column,
                        "position": position
                    })

            constraints = list(constraint_map.values())

            # --------------------------------------------------
            # 4. Set column-level PK and unique membership flags.
            #
            # YES means the column participates in a constraint.
            # It does not necessarily mean the column is
            # individually unique.
            # --------------------------------------------------
            for constraint in constraints:

                table_name = constraint["table_name"]
                constraint_type = constraint["constraint_type"]

                for column_info in constraint["columns"]:

                    column_name = column_info["column_name"]

                    for column in tables.get(table_name, []):

                        if column["column_name"] == column_name:

                            if constraint_type == "PRIMARY KEY":
                                column["primary_key"] = "YES"

                            elif constraint_type == "UNIQUE":
                                column["unique_key"] = "YES"

            # --------------------------------------------------
            # 5. Build grouped foreign-key relationships.
            # --------------------------------------------------
            relationships = [
                constraint
                for constraint in constraints
                if constraint["constraint_type"] == "FOREIGN KEY"
            ]

            # --------------------------------------------------
            # 6. Retrieve view definitions.
            # --------------------------------------------------
            view_definitions = {}

            for name, object_type in object_types.items():

                if object_type == "VIEW":

                    cursor.execute(
                        """
                        SELECT DBMS_METADATA.GET_DDL(
                                       'VIEW', :view_name, USER
                               )
                        FROM DUAL
                                   """, {"view_name": name}
                    )

                    result = cursor.fetchone()[0]

                    if result is not None and hasattr(result, "read"):
                        result = result.read()

                    view_definitions[name] = result

            # --------------------------------------------------
            # 7. Return complete schema context.
            # --------------------------------------------------
            return {
                "object_types": object_types,
                "tables": tables,
                "constraints": constraints,
                "relationships": relationships,
                "view_definitions": view_definitions
            }

    @with_pooled_connection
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

    def _update_sql_statistics(self, success, execution_time, rows=0):
        """
        Update SQL execution statistics safely across threads.
        """

        with self._stats_lock:
            self._sql_stats["total_executions"] += 1

            if success:
                self._sql_stats["successful_executions"] += 1
                self._sql_stats["total_rows_returned"] += rows
            else:
                self._sql_stats["failed_executions"] += 1

            self._sql_stats["total_execution_time_ms"] += execution_time

            self._sql_stats["slowest_execution_ms"] = max(
                self._sql_stats["slowest_execution_ms"],
                execution_time
            )

            if self._sql_stats["fastest_execution_ms"] == 0:
                self._sql_stats["fastest_execution_ms"] = execution_time
            else:
                self._sql_stats["fastest_execution_ms"] = min(
                    self._sql_stats["fastest_execution_ms"],
                    execution_time
                )

            self._sql_stats["last_execution_time_ms"] = execution_time

    def _record_sql_execution(
        self,
        execution_id,
        sql,
        status,
        execution_time,
        rows=0,
        oracle_error_code=None,
        error_message=None
    ):
        """
        Store an SQL execution record in memory.
        """

        from datetime import datetime

        record = {
            "execution_id": execution_id,
            "sql": sql,
            "status": status,
            "execution_time_ms": round(execution_time, 2),
            "rows_returned": rows,
            "oracle_error_code": oracle_error_code,
            "error_message": error_message,
            "executed_at": datetime.now().astimezone().isoformat()
        }

        with self._history_lock:
            self._sql_execution_history.append(record)

            # Keep only the latest 500 records.
            if len(self._sql_execution_history) > self._max_history_records:
                self._sql_execution_history = (
                    self._sql_execution_history[-self._max_history_records:]
                )

    def get_sql_execution_statistics(self):
        """
        Return SQL execution statistics.
        """

        with self._stats_lock:
            stats = self._sql_stats.copy()

        total = stats["total_executions"]

        average_time = (
            stats["total_execution_time_ms"] / total
            if total > 0
            else 0
        )

        return {
            **stats,
            "average_execution_time_ms": round(average_time, 2),
            "total_execution_time_ms": round(
                stats["total_execution_time_ms"], 2
            )
        }

    def get_sql_execution_history(self, limit=50):
        """
        Return recent SQL execution history.

        Args:
            limit: Maximum number of records to return.
        """

        if not isinstance(limit, int) or isinstance(limit, bool):
            raise ValueError("Limit must be an integer.")

        if limit < 1 or limit > 500:
            raise ValueError("Limit must be between 1 and 500.")

        with self._history_lock:
            history = self._sql_execution_history.copy()

        # Return the most recent records first.
        history.reverse()

        return {
            "total_records": len(history),
            "returned_records": min(limit, len(history)),
            "history": history[:limit]
        }

    @with_pooled_connection
    def execute_readonly_sql(self, sql: str) -> list:
        """
        Execute one read-only Oracle SELECT statement.

        Uses SQLGlot for SQL validation and Oracle read-only
        transaction mode as an additional safeguard.
        """

        if not isinstance(sql, str) or not sql.strip():
            raise ValueError("SQL query cannot be empty.")

        sql = sql.strip()

        # 1. Parse SQL using the Oracle dialect.
        try:
            statements = sqlglot.parse(sql, read="oracle")
        except Exception as error:
            raise ValueError(f"Invalid Oracle SQL: {error}")

        # 2. Allow exactly one SQL statement.
        if len(statements) != 1 or statements[0] is None:
            raise ValueError("Only one SQL statement is allowed.")

        parsed_sql = statements[0]

        # 3. Only SELECT statements are allowed.
        # WITH ... SELECT is also represented as a SELECT AST.
        if not isinstance(parsed_sql, exp.Select):
            raise ValueError(
                "Only SELECT and WITH ... SELECT queries are allowed."
            )

        # 4. Reject locking SELECT statements.
        if any(node.__class__.__name__ == "Lock" for node in parsed_sql.walk()):
            raise ValueError("SELECT FOR UPDATE is not allowed.")

        # 5. Block common dangerous Oracle packages.
        # This is an additional safeguard, not a complete security boundary.
        forbidden_packages = [
            "DBMS_",
            "UTL_",
            "HTTPURITYPE",
            "JAVA_",
        ]

        sql_upper = sql.upper()

        for package in forbidden_packages:
            if package in sql_upper:
                raise ValueError(
                    f"Query contains a restricted Oracle package: {package}"
                )

        # 6. Execute using the active pooled connection.
        connection = self.connect()

        # Retrieve Oracle session information.
        database_user = connection.username

        with connection.cursor() as audit_cursor:
            audit_cursor.execute(
                """
                SELECT SYS_CONTEXT('USERENV', 'DB_NAME')
                FROM DUAL
                                 """
            )
            database_name = audit_cursor.fetchone()[0]

        execution_id = str(uuid.uuid4())
        start_time = time.perf_counter()

        try:
            # Clear any previous transaction.
            connection.rollback()

            with connection.cursor() as cursor:

                cursor.execute("SET TRANSACTION READ ONLY")

                cursor.execute(sql)

                if cursor.description is None:
                    raise ValueError(
                        "The query did not return a result set."
                    )

                columns = [
                    description[0]
                    for description in cursor.description
                ]

                rows = cursor.fetchmany(1001)

                truncated = len(rows) > 1000
                rows = rows[:1000]

                result = [
                    {
                        column: self._convert_oracle_value(value)
                        for column, value in zip(columns, row)
                    }
                    for row in rows
                ]

                execution_time = (time.perf_counter() - start_time) * 1000
                self._update_sql_statistics(
                    success=True,
                    execution_time=execution_time,
                    rows=len(result)
                )

                self._record_sql_execution(
                    execution_id=execution_id,
                    sql=sql,
                    status="SUCCESS",
                    execution_time=execution_time,
                    rows=len(result)
                )

                sql_logger.info(
                    "SQL execution SUCCESS | "
                    "Execution ID: %s | "
                    "Database: %s | "
                    "User: %s | "
                    "Duration: %.2f ms | "
                    "Rows: %d | "
                    "Truncated: %s | "
                    "SQL: %s",
                    execution_id,
                    database_name,
                    database_user,
                    execution_time,
                    len(result),
                    truncated,
                    sql
                )

                return {
                    "columns": columns,
                    "rows": result,
                    "row_count": len(result),
                    "truncated": truncated,
                    "max_rows": 1000
                }

        except oracledb.DatabaseError as error:

            error_details = error.args[0] if error.args else error

            oracle_error_code = getattr(
                error_details,
                "code",
                None
            )

            oracle_error_message = getattr(
                error_details,
                "message",
                str(error_details)
            )

            execution_time = (time.perf_counter() - start_time) * 1000

            self._record_sql_execution(
                execution_id=execution_id,
                sql=sql,
                status="FAILED",
                execution_time=execution_time,
                rows=0,
                oracle_error_code=oracle_error_code,
                error_message=oracle_error_message
            )

            self._update_sql_statistics(
                success=False,
                execution_time=execution_time
            )

            sql_logger.error(
                "SQL execution FAILED | "
                "Execution ID: %s | "
                "Database: %s | "
                "User: %s | "
                "Duration: %.2f ms | "
                "Oracle Error Code: %s | "
                "Error Message: %s | "
                "SQL: %s",
                execution_id,
                database_name,
                database_user,
                execution_time,
                oracle_error_code,
                oracle_error_message,
                sql
            )

            error_details = error.args[0] if error.args else error

            raise ValueError(
                f"Oracle SQL execution error: {error_details}"
            ) from error

        finally:
            connection.rollback()
