
import oracledb
from getpass import getpass

import json
from pathlib import Path

import config


def get_connection():
    """Create and return an Oracle database connection."""

    password = getpass("Oracle password: ")

    dsn = oracledb.makedsn(
        config.DB_HOST,
        config.DB_PORT,
        service_name=config.DB_SERVICE
    )

    connection = oracledb.connect(
        user=config.DB_USER,
        password=password,
        dsn=dsn
    )

    return connection


def test_connection():
    """Test Oracle connection using SELECT SYSDATE FROM DUAL."""

    try:
        with get_connection() as connection:
            with connection.cursor() as cursor:

                cursor.execute("SELECT SYSDATE FROM DUAL")

                result = cursor.fetchone()

                print("\nConnection successful!")
                print("Oracle database date:", result[0])

    except oracledb.Error as error:
        print("\nOracle connection failed.")
        print("Error:", error)



def show_database_info():
    """Display basic information about the connected Oracle database."""

    try:
        with get_connection() as connection:
            with connection.cursor() as cursor:

                cursor.execute("""
                    SELECT
                        SYS_CONTEXT('USERENV', 'SESSION_USER'),
                        SYS_CONTEXT('USERENV', 'CURRENT_SCHEMA'),
                        SYS_CONTEXT('USERENV', 'DB_NAME'),
                        SYSDATE
                    FROM DUAL
                """)

                result = cursor.fetchone()

                print("\n========== DATABASE INFORMATION ==========")
                print("Connected User :", result[0])
                print("Current Schema :", result[1])
                print("Database Name  :", result[2])
                print("Database Date  :", result[3])

                cursor.execute("""
                    SELECT VERSION
                    FROM PRODUCT_COMPONENT_VERSION
                    WHERE PRODUCT LIKE 'Oracle Database%'
                """)

                version = cursor.fetchone()

                if version:
                    print("Oracle Version :", version[0])
                else:
                    print("Oracle Version : Not available")

                print("==========================================")

    except oracledb.Error as error:
        print("\nUnable to retrieve database information.")
        print("Oracle error:", error)




def list_accessible_tables():
    """Display tables owned by the connected Oracle user."""

    try:
        with get_connection() as connection:
            with connection.cursor() as cursor:

                cursor.execute("""
                    SELECT
                        OWNER,
                        TABLE_NAME
                    FROM ALL_TABLES
                    WHERE OWNER = SYS_CONTEXT('USERENV', 'SESSION_USER')
                    ORDER BY TABLE_NAME
                """)

                tables = cursor.fetchall()

                print("\n========== YOUR SCHEMA TABLES ==========")

                if not tables:
                    print("No tables found in your schema.")
                else:
                    print(f"Total tables: {len(tables)}\n")

                    print(f"{'SL':<5} {'TABLE NAME'}")
                    print("-" * 55)

                    for sl, (owner, table_name) in enumerate(tables, start=1):
                        print(f"{sl:<5} {table_name}")

                print("========================================")

    except oracledb.Error as error:
        print("\nUnable to retrieve tables.")
        print("Oracle error:", error)






def get_schema_metadata():
    """
    Retrieve table and column metadata
    from the connected user's Oracle schema.
    """

    try:
        with get_connection() as connection:
            with connection.cursor() as cursor:

                cursor.execute("""
                    SELECT
                        c.TABLE_NAME,
                        c.COLUMN_NAME,
                        c.DATA_TYPE,
                        c.DATA_LENGTH,
                        c.DATA_PRECISION,
                        c.DATA_SCALE,
                        c.NULLABLE,
                        CASE
                            WHEN pk.COLUMN_NAME IS NOT NULL
                            THEN 'YES'
                            ELSE 'NO'
                        END AS IS_PRIMARY_KEY

                    FROM USER_TAB_COLUMNS c

                    LEFT JOIN (
                        SELECT
                            cc.TABLE_NAME,
                            cc.COLUMN_NAME
                        FROM USER_CONSTRAINTS uc
                        JOIN USER_CONS_COLUMNS cc
                          ON uc.CONSTRAINT_NAME = cc.CONSTRAINT_NAME
                         AND uc.TABLE_NAME = cc.TABLE_NAME
                        WHERE uc.CONSTRAINT_TYPE = 'P'
                    ) pk
                      ON c.TABLE_NAME = pk.TABLE_NAME
                     AND c.COLUMN_NAME = pk.COLUMN_NAME

                    ORDER BY c.TABLE_NAME, c.COLUMN_ID
                """)

                metadata = cursor.fetchall()

                print("\n========== SCHEMA DISCOVERY ==========")

                current_table = None
                table_count = 0
                column_count = 0

                for row in metadata:

                    table_name = row[0]
                    column_name = row[1]
                    data_type = row[2]
                    data_length = row[3]
                    precision = row[4]
                    scale = row[5]
                    nullable = row[6]
                    primary_key = row[7]

                    if table_name != current_table:
                        current_table = table_name
                        table_count += 1

                        print(f"\nTABLE: {table_name}")
                        print("-" * 80)
                        print(
                            f"{'COLUMN':<25}"
                            f"{'DATA TYPE':<25}"
                            f"{'NULL':<8}"
                            f"{'PK':<5}"
                        )

                    if data_type == "NUMBER" and precision is not None:
                        if scale is not None and scale > 0:
                            data_type_display = (
                                f"NUMBER({precision},{scale})"
                            )
                        else:
                            data_type_display = f"NUMBER({precision})"

                    elif data_type in ("VARCHAR2", "CHAR"):
                        data_type_display = (
                            f"{data_type}({data_length})"
                        )

                    else:
                        data_type_display = data_type

                    print(
                        f"{column_name:<25}"
                        f"{data_type_display:<25}"
                        f"{nullable:<8}"
                        f"{primary_key:<5}"
                    )

                    column_count += 1

                print("\n========== SUMMARY ==========")
                print("Total tables :", table_count)
                print("Total columns:", column_count)
                print("=============================")

    except oracledb.Error as error:
        print("\nSchema discovery failed.")
        print("Oracle error:", error)




def export_schema_metadata():
    """Export Oracle schema metadata to a JSON file."""

    try:
        with get_connection() as connection:
            with connection.cursor() as cursor:

                cursor.execute("""
                    SELECT
                        c.TABLE_NAME,
                        c.COLUMN_NAME,
                        c.DATA_TYPE,
                        c.DATA_LENGTH,
                        c.DATA_PRECISION,
                        c.DATA_SCALE,
                        c.NULLABLE,
                        CASE
                            WHEN pk.COLUMN_NAME IS NOT NULL
                            THEN 'YES'
                            ELSE 'NO'
                        END AS IS_PRIMARY_KEY
                    FROM USER_TAB_COLUMNS c
                    LEFT JOIN (
                        SELECT
                            cc.TABLE_NAME,
                            cc.COLUMN_NAME
                        FROM USER_CONSTRAINTS uc
                        JOIN USER_CONS_COLUMNS cc
                          ON uc.CONSTRAINT_NAME = cc.CONSTRAINT_NAME
                         AND uc.TABLE_NAME = cc.TABLE_NAME
                        WHERE uc.CONSTRAINT_TYPE = 'P'
                    ) pk
                      ON c.TABLE_NAME = pk.TABLE_NAME
                     AND c.COLUMN_NAME = pk.COLUMN_NAME
                    ORDER BY c.TABLE_NAME, c.COLUMN_ID
                """)

                rows = cursor.fetchall()

                schema = {}

                for row in rows:
                    table_name = row[0]

                    if table_name not in schema:
                        schema[table_name] = []

                    schema[table_name].append({
                        "column_name": row[1],
                        "data_type": row[2],
                        "data_length": row[3],
                        "data_precision": row[4],
                        "data_scale": row[5],
                        "nullable": row[6],
                        "primary_key": row[7]
                    })

                output_file = (
                    Path(__file__).resolve().parent
                    / "schema_metadata.json"
                )

                with open(
                    output_file,
                    "w",
                    encoding="utf-8"
                ) as file:
                    json.dump(
                        schema,
                        file,
                        indent=4,
                        ensure_ascii=False
                    )

                print("\nSchema export successful!")
                print("Total tables:", len(schema))
                print("Total columns:", len(rows))
                print("File location:", output_file)

    except oracledb.Error as error:
        print("\nSchema export failed.")
        print("Oracle error:", error)

    except OSError as error:
        print("\nUnable to write schema file.")
        print("Error:", error)




def export_schema_metadata():
    """Export Oracle tables, columns and relationships to JSON."""

    try:
        with get_connection() as connection:
            with connection.cursor() as cursor:

                # 1. Retrieve table and column metadata
                cursor.execute("""
                    SELECT
                        c.TABLE_NAME,
                        c.COLUMN_NAME,
                        c.DATA_TYPE,
                        c.DATA_LENGTH,
                        c.DATA_PRECISION,
                        c.DATA_SCALE,
                        c.NULLABLE,
                        CASE
                            WHEN pk.COLUMN_NAME IS NOT NULL
                            THEN 'YES'
                            ELSE 'NO'
                        END AS IS_PRIMARY_KEY
                    FROM USER_TAB_COLUMNS c
                    LEFT JOIN (
                        SELECT
                            cc.TABLE_NAME,
                            cc.COLUMN_NAME
                        FROM USER_CONSTRAINTS uc
                        JOIN USER_CONS_COLUMNS cc
                          ON uc.CONSTRAINT_NAME = cc.CONSTRAINT_NAME
                         AND uc.TABLE_NAME = cc.TABLE_NAME
                        WHERE uc.CONSTRAINT_TYPE = 'P'
                    ) pk
                      ON c.TABLE_NAME = pk.TABLE_NAME
                     AND c.COLUMN_NAME = pk.COLUMN_NAME
                    ORDER BY c.TABLE_NAME, c.COLUMN_ID
                """)

                rows = cursor.fetchall()
                tables = {}

                for row in rows:
                    table_name = row[0]

                    if table_name not in tables:
                        tables[table_name] = []

                    tables[table_name].append({
                        "column_name": row[1],
                        "data_type": row[2],
                        "data_length": row[3],
                        "data_precision": row[4],
                        "data_scale": row[5],
                        "nullable": row[6],
                        "primary_key": row[7]
                    })

                # 2. Retrieve foreign key relationships
                cursor.execute("""
                    SELECT
                        fk.TABLE_NAME,
                        fk.CONSTRAINT_NAME,
                        fkc.COLUMN_NAME,
                        pk.TABLE_NAME,
                        pkc.COLUMN_NAME,
                        fk.STATUS,
                        fk.DELETE_RULE
                    FROM USER_CONSTRAINTS fk
                    JOIN USER_CONS_COLUMNS fkc
                      ON fk.CONSTRAINT_NAME = fkc.CONSTRAINT_NAME
                     AND fk.TABLE_NAME = fkc.TABLE_NAME
                    JOIN USER_CONSTRAINTS pk
                      ON fk.R_CONSTRAINT_NAME = pk.CONSTRAINT_NAME
                    JOIN USER_CONS_COLUMNS pkc
                      ON pk.CONSTRAINT_NAME = pkc.CONSTRAINT_NAME
                     AND fkc.POSITION = pkc.POSITION
                    WHERE fk.CONSTRAINT_TYPE = 'R'
                    ORDER BY fk.TABLE_NAME, fk.CONSTRAINT_NAME,
                             fkc.POSITION
                """)

                fk_rows = cursor.fetchall()

                relationships = {}

                for row in fk_rows:
                    fk_name = row[1]
                    child_table = row[0]

                    if fk_name not in relationships:
                        relationships[fk_name] = {
                            "constraint_name": fk_name,
                            "child_table": child_table,
                            "child_columns": [],
                            "parent_table": row[3],
                            "parent_columns": [],
                            "status": row[5],
                            "delete_rule": row[6]
                        }

                    relationships[fk_name]["child_columns"].append(row[2])
                    relationships[fk_name]["parent_columns"].append(row[4])

                # 3. Prepare JSON output
                schema_data = {
                    "tables": tables,
                    "relationships": list(relationships.values())
                }

                output_file = (
                    Path(__file__).resolve().parent
                    / "schema_metadata.json"
                )

                with open(
                    output_file,
                    "w",
                    encoding="utf-8"
                ) as file:
                    json.dump(
                        schema_data,
                        file,
                        indent=4,
                        ensure_ascii=False
                    )

                print("\n========== SCHEMA EXPORT ==========")
                print("Total tables:", len(tables))
                print("Total columns:", len(rows))
                print("Total foreign keys:", len(relationships))
                print("Export successful!")
                print("File:", output_file)
                print("===================================")

    except oracledb.Error as error:
        print("\nSchema export failed.")
        print("Oracle error:", error)

    except OSError as error:
        print("\nUnable to write schema file.")
        print("Error:", error)






def generate_ai_schema_context():
    """Generate a readable schema context file for AI assistance."""

    try:
        output_file = (
            Path(__file__).resolve().parent
            / "schema_metadata.json"
        )

        if not output_file.exists():
            print("\nSchema metadata not found.")
            print("Please run option 4 first.")
            return

        with open(output_file, "r", encoding="utf-8") as file:
            schema_data = json.load(file)

        context = []

        context.append("ORACLE DATABASE SCHEMA CONTEXT")
        context.append("=" * 60)
        context.append("Use Oracle SQL syntax when generating queries.")
        context.append("Only use tables and columns listed below.")
        context.append("Do not assume undocumented relationships.")
        context.append("")

        # Table and column information
        context.append("TABLE DEFINITIONS")
        context.append("-" * 60)

        for table_name, columns in schema_data["tables"].items():

            context.append(f"\nTABLE: {table_name}")

            for column in columns:
                details = (
                    f"  - {column['column_name']}"
                    f" | TYPE: {column['data_type']}"
                    f" | NULLABLE: {column['nullable']}"
                    f" | PRIMARY KEY: {column['primary_key']}"
                )

                context.append(details)

        # Foreign key information
        context.append("\n\nTABLE RELATIONSHIPS")
        context.append("-" * 60)

        if schema_data["relationships"]:

            for relationship in schema_data["relationships"]:

                child_columns = ", ".join(
                    relationship["child_columns"]
                )

                parent_columns = ", ".join(
                    relationship["parent_columns"]
                )

                context.append(
                    f"{relationship['child_table']} "
                    f"({child_columns}) REFERENCES "
                    f"{relationship['parent_table']} "
                    f"({parent_columns})"
                )

        else:
            context.append("No foreign key relationships found.")

        # Save context
        context_file = (
            Path(__file__).resolve().parent
            / "ai_schema_context.txt"
        )

        with open(
            context_file,
            "w",
            encoding="utf-8"
        ) as file:
            file.write("\n".join(context))

        print("\nAI schema context generated successfully!")
        print("File:", context_file)

    except (OSError, json.JSONDecodeError, KeyError) as error:
        print("\nUnable to generate AI schema context.")
        print("Error:", error)






def generate_chatgpt_prompt():
    """Prepare a ChatGPT-ready Oracle SQL assistant prompt."""

    context_file = (
        Path(__file__).resolve().parent
        / "ai_schema_context.txt"
    )

    if not context_file.exists():
        print("\nAI schema context not found.")
        print("Please run option 5 first.")
        return

    try:
        with open(context_file, "r", encoding="utf-8") as file:
            schema_context = file.read()

        prompt = f"""
You are an expert Oracle Database Assistant.

MY OBJECTIVE:
Help me write accurate Oracle SQL queries using
my actual database schema.

IMPORTANT INSTRUCTIONS:
1. Always use Oracle SQL syntax.
2. Use only tables and columns present in the schema.
3. Never invent table or column names.
4. Use documented foreign-key relationships for JOINs.
5. Explain the query in simple terms.
6. Format SQL code clearly.
7. Prefer efficient SQL queries.
8. Use bind variables for user-supplied values.
9. Do not execute any query.
10. If required schema information is missing, ask me.

DATABASE SCHEMA:

{schema_context}

MY DATABASE QUESTION:

[WRITE YOUR DATABASE QUESTION HERE]

EXPECTED RESPONSE:
1. Oracle SQL query.
2. Explanation of the query.
3. Tables and columns used.
4. Any assumptions or missing information.
"""

        output_file = (
            Path(__file__).resolve().parent
            / "chatgpt_prompt.txt"
        )

        with open(output_file, "w", encoding="utf-8") as file:
            file.write(prompt)

        print("\nChatGPT prompt generated successfully!")
        print("File:", output_file)
        print("\nOpen the file and replace the question placeholder.")

    except OSError as error:
        print("\nUnable to generate ChatGPT prompt.")
        print("Error:", error)







