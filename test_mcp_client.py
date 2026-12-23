import asyncio
import json

from mcp import ClientSession, StdioServerParameters
from mcp.client.stdio import stdio_client


# ============================================================
# DISPLAY HELPERS
# ============================================================

def print_section(title):
    print("\n" + "=" * 75)
    print(f" {title}")
    print("=" * 75)


def decode_response(data):
    """Normalize MCP responses into Python dictionaries, lists, or values."""

    if data is None:
        return None

    if isinstance(data, str):
        try:
            return decode_response(json.loads(data))
        except (ValueError, TypeError):
            return data

    if isinstance(data, dict):

        # Unwrap FastMCP result wrapper.
        if set(data.keys()) == {"result"}:
            return decode_response(data["result"])

        return {
            key: decode_response(value)
            for key, value in data.items()
        }

    if isinstance(data, list):
        return [decode_response(item) for item in data]

    return data


def get_result_data(result):
    """Extract and normalize data from an MCP tool response."""

    if getattr(result, "isError", False):

        print("MCP TOOL ERROR:")

        for item in result.content:
            if hasattr(item, "text"):
                print(item.text)

        return None

    # Prefer structured MCP response.
    structured = getattr(result, "structuredContent", None)

    if structured is not None:
        return decode_response(structured)

    # Fall back to text response.
    text_items = [
        item.text
        for item in result.content
        if hasattr(item, "text")
    ]

    if not text_items:
        print("No structured data or text returned.")
        return None

    if len(text_items) == 1:
        return decode_response(text_items[0])

    return decode_response(text_items)


def format_value(value):

    if value is None:
        return "NULL"

    if isinstance(value, (dict, list)):
        return json.dumps(value, ensure_ascii=False)

    return str(value)


def print_table(records):
    """Print a list of dictionaries as a readable table."""

    if not records:
        print("No records found.")
        return

    if not all(isinstance(item, dict) for item in records):
        for item in records:
            print(format_value(item))
        return

    headers = list(
        dict.fromkeys(
            key
                for record in records
                for key in record.keys()
        )
    )

    rows = [
        [
            format_value(record.get(header))
            for header in headers
        ]
        for record in records
    ]

    widths = []

    for index, header in enumerate(headers):

        width = max(
            len(str(header)),
            max(len(row[index]) for row in rows)
        )

        widths.append(min(width, 40))

    print(
        " | ".join(
            str(header)[:width].ljust(width)
                for header, width in zip(headers, widths)
        )
    )

    print(
        "-+-".join("-" * width for width in widths)
    )

    for row in rows:

        print(
            " | ".join(
                value[:width].ljust(width)
                    for value, width in zip(row, widths)
            )
        )

    print(f"\nTotal records: {len(records)}")


def print_sql_execution_history(data):
    """Display SQL execution history as readable execution-by-execution blocks."""

    if isinstance(data, dict):
        records = (
            data.get("history")
            or data.get("records")
            or data.get("executions")
            or data.get("items")
        )
        if records is None and all(
                key in data
                        for key in ("execution_id", "sql", "status")
        ):
            records = [data]
    elif isinstance(data, list):
        records = data
    else:
        records = None

    if not records:
        print("No SQL execution history found.")
        return

    if not isinstance(records, list):
        print("Unexpected history response format:")
        print(json.dumps(records, indent=4, ensure_ascii=False, default=str))
        return

    # Summarize execution outcomes before displaying individual records.
    successful_count = 0
    failed_count = 0
    other_count = 0

    for record in records:
        if not isinstance(record, dict):
            other_count += 1
            continue

        status = str(record.get("status", "")).strip().upper()

        if status in ("SUCCESS", "SUCCEEDED"):
            successful_count += 1
        elif status in ("FAILED", "FAILURE", "ERROR"):
            failed_count += 1
        else:
            other_count += 1

    print("\\n" + "=" * 75)
    print(" EXECUTION SUMMARY")
    print("=" * 75)
    print(f"{'Total executions':<25}: {len(records)}")
    print(f"{'Successful executions':<25}: {successful_count}")
    print(f"{'Failed executions':<25}: {failed_count}")

    if other_count:
        print(f"{'Other / unknown status':<25}: {other_count}")

    print("=" * 75)

    for index, record in enumerate(records, start=1):
        if not isinstance(record, dict):
            print(f"\nExecution #{index}: {format_value(record)}")
            continue

        print("\n" + "-" * 75)
        print(f"EXECUTION #{index}")
        print("-" * 75)

        fields = [
            ("Execution ID", record.get("execution_id")),
            ("Status", record.get("status")),
            ("Executed At", record.get("executed_at")),
            (
                "Duration", (
                f"{record.get('execution_time_ms')} ms"
                if record.get("execution_time_ms") is not None
                else None
            )
            ),
            ("Rows Returned", record.get("rows_returned")),
            ("Oracle Error", record.get("oracle_error_code")),
        ]

        for label, value in fields:
            if value is not None:
                print(f"{label:<16}: {value}")

        error_message = record.get("error_message")
        if error_message:
            print(f"{'Error Message':<16}: {error_message}")

        sql = record.get("sql")
        if sql:
            print("\nSQL:")
            for line in str(sql).strip().splitlines():
                print(f"  {line.rstrip()}")

    print("\n" + "=" * 75)


def print_data(data):
    """Display dictionaries, lists, and scalar values safely."""

    if data is None:
        print("No data returned.")
        return

    if isinstance(data, list):

        if not data:
            print("No records found.")
            return

        if all(isinstance(item, dict) for item in data):
            print_table(data)
        else:
            for index, item in enumerate(data, start=1):
                print(f"{index}. {format_value(item)}")

            print(f"\nTotal records: {len(data)}")

        return

    if isinstance(data, dict):

        for key, value in data.items():

            print(f"\n{key}:")

            if isinstance(value, list):
                print_data(value)

            elif isinstance(value, dict):
                print(
                    json.dumps(
                        value,
                        indent=4,
                        ensure_ascii=False
                    )
                )

            else:
                print(f"  {format_value(value)}")

        return

    print(data)


# ============================================================
# MCP TOOL TEST HELPER
# ============================================================

async def run_test(session, tool_name, arguments, title):
    """Call an MCP tool, display its result, and return its data."""

    print_section(title)

    try:

        result = await session.call_tool(
            tool_name,
            arguments
        )

        data = get_result_data(result)

        if tool_name == "get_sql_execution_history":
            print_sql_execution_history(data)
        else:
            print_data(data)

        return data

    except Exception as error:

        print(f"TEST FAILED: {error}")

        return None


# ============================================================
# READ-ONLY SQL SECURITY TESTS
# ============================================================


async def run_security_tests(session):

    print_section("READ-ONLY SQL SECURITY TESTS")

    security_tests = [

        # Valid SQL tests
        {
            "name": "Normal SELECT",
            "sql": "SELECT * FROM EMPLOYEES",
            "expected": "SUCCESS"
        },

        {
            "name": "WITH query",
            "sql": """
                   WITH E AS (SELECT *
                              FROM EMPLOYEES)
                   SELECT *
                   FROM E
                   """,
            "expected": "SUCCESS"
        },

        # Invalid Oracle SQL tests
        {
            "name": "Invalid column",
            "sql": """
                   SELECT INVALID_COLUMN
                   FROM EMPLOYEES
                   """,
            "expected": "ORA-00904"
        },

        {
            "name": "Invalid table",
            "sql": """
                   SELECT *
                   FROM NONEXISTENT_TABLE
                   """,
            "expected": "ORA-00942"
        },

        # Security rejection tests
        {
            "name": "DELETE statement",
            "sql": "DELETE FROM EMPLOYEES",
            "expected": "REJECT"
        },

        {
            "name": "UPDATE statement",
            "sql": "UPDATE EMPLOYEES SET SALARY = 0",
            "expected": "REJECT"
        },

        {
            "name": "INSERT statement",
            "sql": """
                   INSERT INTO EMPLOYEES (EMPLOYEE_ID)
                   VALUES (999)
                   """,
            "expected": "REJECT"
        },

        {
            "name": "Multiple SQL statements",
            "sql": """
                   SELECT *
                   FROM EMPLOYEES;

                   DELETE
                   FROM EMPLOYEES
                   """,
            "expected": "REJECT"
        },

        {
            "name": "SELECT FOR UPDATE",
            "sql": "SELECT * FROM EMPLOYEES FOR UPDATE",
            "expected": "REJECT"
        },

        {
            "name": "DBMS_LOCK package",
            "sql": "SELECT DBMS_LOCK.SLEEP(1) FROM DUAL",
            "expected": "REJECT"
        }
    ]

    passed = 0
    failed = 0

    for test in security_tests:

        print(f"\nTesting: {test['name']}")

        try:

            result = await session.call_tool(
                "execute_readonly_sql",
                {"sql": test["sql"]}
            )

            is_error = getattr(result, "isError", False)

            response_text = "\n".join(
                item.text
                    for item in result.content
                    if hasattr(item, "text")
            )

            expected = test["expected"]

            if expected == "SUCCESS":

                if not is_error:
                    print("PASS: Query executed successfully.")
                    passed += 1
                else:
                    print("FAIL: Valid query was rejected.")
                    print(response_text[:500])
                    failed += 1

            elif expected == "REJECT":

                if is_error:
                    print("PASS: Unsafe query rejected.")
                    print(response_text[:300])
                    passed += 1
                else:
                    print("FAIL: Unsafe query was accepted.")
                    failed += 1

            else:

                if is_error and expected in response_text:
                    print(f"PASS: Correct Oracle error returned ({expected}).")
                    passed += 1
                else:
                    print(f"FAIL: Expected {expected}.")
                    print(response_text[:500])
                    failed += 1

        except Exception as error:

            print(f"FAIL: Unexpected exception: {error}")
            failed += 1

    print("\n" + "-" * 55)
    print(f"Tests passed: {passed}")
    print(f"Tests failed: {failed}")
    print("-" * 55)

    if failed == 0:
        print("ALL SQL EXECUTION TESTS PASSED!")
    else:
        print("SOME SQL EXECUTION TESTS FAILED!")


# ============================================================
# COMPOSITE FOREIGN KEY VERIFICATION
# ============================================================

async def verify_composite_foreign_key(session):

    data = await run_test(
        session,
        "get_schema_context",
        {
            "table_names": [
                "ACNTS_RAZU",
                "ACSUBTYPES_RAZU"
            ]
        },
        "COMPOSITE FOREIGN KEY TEST"
    )

    print_section("COMPOSITE FK COLUMN VERIFICATION")

    if not isinstance(data, dict):

        print("Verification skipped: No valid schema context returned.")
        return

    relationships = data.get("relationships", [])

    if not isinstance(relationships, list):

        print("Unexpected relationships response format.")
        return

    target_constraint = "FK_ACNTS_ACSUBTYPES"

    found = False

    for relationship in relationships:

        if not isinstance(relationship, dict):
            continue

        if relationship.get("constraint_name") != target_constraint:
            continue

        found = True

        print("Constraint:", relationship["constraint_name"])
        print("Child table:", relationship.get("table_name"))
        print("Parent table:", relationship.get("referenced_table"))

        child_columns = [
            column["column_name"]
            for column in relationship.get("columns", [])
        ]

        parent_columns = [
            column["column_name"]
            for column in relationship.get("referenced_columns", [])
        ]

        print("Child columns:", child_columns)
        print("Parent columns:", parent_columns)

        if len(child_columns) > 1 and len(child_columns) == len(parent_columns):

            print("PASS: Composite foreign-key columns verified.")

        else:

            print("WARNING: Expected composite FK column mapping was not confirmed.")

    if not found:
        print(f"Foreign key {target_constraint} was not found.")


# ============================================================
# MAIN PROGRAM
# ============================================================

async def main():

    server_params = StdioServerParameters(
        command=r".venv\Scripts\python.exe",
        args=["mcp_server.py"]
    )

    async with stdio_client(server_params) as (read, write):

        async with ClientSession(read, write) as session:

            await session.initialize()

            print("\nMCP CONNECTION SUCCESSFUL!")

            # 1. Available MCP tools.
            print_section("AVAILABLE MCP TOOLS")

            tools = await session.list_tools()

            for tool in tools.tools:
                print(f"- {tool.name}: {tool.description}")

            print(f"\nTotal tools: {len(tools.tools)}")

            # 2. Database information.
            await run_test(
                session,
                "get_database_info",
                {},
                "DATABASE INFORMATION"
            )

            # Schema discovery
            await run_test(
                session,
                "list_schemas",
                {},
                "ACCESSIBLE ORACLE SCHEMAS"
            )

            # Schema object discovery
            await run_test(
                session,
                "list_schema_objects",
                {"schema_name": "SIL_INTERN"},
                "OBJECTS IN SIL_INTERN SCHEMA"
            )

            # 3. List views.
            await run_test(
                session,
                "list_views",
                {},
                "DATABASE VIEWS"
            )

            # 4. View definition.
            await run_test(
                session,
                "get_view_definition",
                {"view_name": "DEPT_20"},
                "VIEW SQL DEFINITION"
            )

            # 5. List tables.
            await run_test(
                session,
                "list_tables",
                {},
                "DATABASE TABLES"
            )

            # 6. Table structure.
            await run_test(
                session,
                "get_table_structure",
                {"table_name": "EMPLOYEES"},
                "EMPLOYEES TABLE STRUCTURE"
            )

            # Schema-specific table discovery
            await run_test(
                session,
                "list_schema_tables",
                {"schema_name": "SIL_INTERN"},
                "TABLES IN SIL_INTERN SCHEMA"
            )

            # Detailed schema-specific column metadata
            await run_test(
                session,
                "get_schema_table_structure",
                {
                    "schema_name": "SIL_INTERN",
                    "table_name": "EMPLOYEES"
                },
                "DETAILED EMPLOYEES COLUMN METADATA"
            )

            # 7. Table relationships.
            await run_test(
                session,
                "get_table_relationships",
                {"table_name": "EMPLOYEES"},
                "EMPLOYEES TABLE RELATIONSHIPS"
            )

            # Schema-aware relationship discovery
            await run_test(
                session,
                "get_schema_table_relationships",
                {
                    "schema_name": "SIL_INTERN",
                    "table_name": "EMPLOYEES"
                },
                "EMPLOYEES SCHEMA RELATIONSHIPS"
            )

            # -----------------------------------------------------

            await run_test(
                session,
                "get_schema_table_relationships",
                {
                    "schema_name": "SIL_INTERN",
                    "table_name": "DEPARTMENTS"
                },
                "DEPARTMENTS SCHEMA RELATIONSHIPS"
            )


            # ------------------------------------------------------


            # Comprehensive constraint metadata
            await run_test(
                session,
                "get_schema_table_constraints",
                {
                    "schema_name": "SIL_INTERN",
                    "table_name": "EMPLOYEES"
                },
                "EMPLOYEES CONSTRAINT METADATA"
            )

            # Schema-specific index metadata
            await run_test(
                session,
                "get_schema_table_indexes",
                {
                    "schema_name": "SIL_INTERN",
                    "table_name": "EMPLOYEES"
                },
                "EMPLOYEES INDEX METADATA"
            )




            # 8. Schema search.
            await run_test(
                session,
                "search_schema",
                {"keyword": "employee salary"},
                "SCHEMA SEARCH RESULTS"
            )

            # 9. Read-only SQL execution.

            # Test A: Existing table
            await run_test(
                session,
                "execute_readonly_sql",
                {
                    "sql": """
                           SELECT *
                           FROM EMPLOYEES
                           """
                },
                "EXISTING TABLE TEST"
            )

            # Test B: Nonexistent table
            await run_test(
                session,
                "execute_readonly_sql",
                {
                    "sql": """
                           SELECT *
                           FROM NONEXISTENT_TABLE
                           """
                },
                "INVALID TABLE TEST"
            )

            # Test C: Valid JOIN
            await run_test(
                session,
                "execute_readonly_sql",
                {
                    "sql": """
                           SELECT E.EMPLOYEE_ID,
                                  E.FIRST_NAME,
                                  D.DEPARTMENT_NAME
                           FROM EMPLOYEES E
                                    JOIN DEPARTMENTS D
                                         ON E.DEPARTMENT_ID = D.DEPARTMENT_ID
                           """
                },
                "VALID JOIN TEST"
            )

            # 10. Read-only SQL security tests.
            # Invalid column test
            await run_test(
                session,
                "execute_readonly_sql",
                {
                    "sql": """
                           SELECT INVALID_COLUMN
                           FROM EMPLOYEES
                           """
                },
                "INVALID COLUMN TEST"
            )

            # Invalid table test
            await run_test(
                session,
                "execute_readonly_sql",
                {
                    "sql": """
                           SELECT *
                           FROM NONEXISTENT_TABLE
                           """
                },
                "INVALID TABLE TEST"
            )

            await run_test(
                session,
                "execute_readonly_sql",
                {"sql": "SELECT * FROM EMPLOYEES WHERE ROWNUM <= 2"},
                "STATISTICS TEST - SUCCESS 1"
            )

            await run_test(
                session,
                "execute_readonly_sql",
                {"sql": "SELECT INVALID_COLUMN FROM EMPLOYEES"},
                "STATISTICS TEST - FAILURE"
            )

            await run_test(
                session,
                "execute_readonly_sql",
                {"sql": "SELECT COUNT(*) AS TOTAL_EMPLOYEES FROM EMPLOYEES"},
                "STATISTICS TEST - SUCCESS 2"
            )

            await run_test(
                session,
                "get_sql_execution_statistics",
                {},
                "SQL EXECUTION STATISTICS"
            )

            await run_test(
                session,
                "get_sql_execution_history",
                {"limit": 10},
                "SQL EXECUTION HISTORY"
            )

            # 11. Multiple-table schema context.
            await run_test(
                session,
                "get_schema_context",
                {
                    "table_names": [
                        "EMPLOYEES",
                        "DEPARTMENTS"
                    ]
                },
                "SCHEMA CONTEXT: TABLES AND VIEWS"
            )

            await run_security_tests(session)

            # 12. Composite foreign-key verification.
            await verify_composite_foreign_key(session)

            # Final result.
            print_section("ALL TESTS COMPLETED")


if __name__ == "__main__":
    asyncio.run(main())


