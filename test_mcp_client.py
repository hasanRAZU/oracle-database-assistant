
import asyncio
import json

from mcp import ClientSession, StdioServerParameters
from mcp.client.stdio import stdio_client


def print_section(title):
    print("\n" + "=" * 75)
    print(f" {title}")
    print("=" * 75)


def decode_response(data):
    """
    Normalize MCP responses into Python dictionaries, lists, or values.
    Handles JSON strings and FastMCP result wrappers.
    """

    if data is None:
        return None

    # Decode JSON strings when possible.
    if isinstance(data, str):
        try:
            return decode_response(json.loads(data))
        except (ValueError, TypeError):
            return data

    # Normalize dictionaries.
    if isinstance(data, dict):

        # Unwrap FastMCP result wrapper.
        if set(data.keys()) == {"result"}:
            return decode_response(data["result"])

        return {
            key: decode_response(value)
            for key, value in data.items()
        }

    # Normalize lists.
    if isinstance(data, list):
        return [decode_response(item) for item in data]

    return data


def get_result_data(result):
    """Extract and normalize data from an MCP tool response."""

    if result.isError:
        print("MCP TOOL ERROR:")
        for item in result.content:
            if hasattr(item, "text"):
                print(item.text)
        return None

    structured = getattr(result, "structuredContent", None)

    if structured is not None:
        return decode_response(structured)

    text_items = [
        item.text
        for item in result.content
        if hasattr(item, "text")
    ]

    if not text_items:
        return None

    if len(text_items) == 1:
        return decode_response(text_items[0])

    return decode_response(text_items)


def print_table(records):
    """Print a list of dictionaries as a readable table."""

    if not records:
        print("No records found.")
        return

    if not all(isinstance(item, dict) for item in records):
        print_data(records)
        return

    headers = list(dict.fromkeys(
        key
        for record in records
        for key in record.keys()
    ))

    rows = []

    for record in records:
        rows.append([
            format_value(record.get(header))
            for header in headers
        ])

    widths = []

    for index, header in enumerate(headers):
        width = max(
            len(str(header)),
            max(len(row[index]) for row in rows)
        )
        widths.append(min(width, 40))

    header_line = " | ".join(
        str(header)[:width].ljust(width)
        for header, width in zip(headers, widths)
    )

    separator = "-+-".join("-" * width for width in widths)

    print(header_line)
    print(separator)

    for row in rows:
        print(" | ".join(
            value[:width].ljust(width)
            for value, width in zip(row, widths)
        ))

    print(f"\nTotal records: {len(records)}")


def format_value(value):
    if value is None:
        return "NULL"

    if isinstance(value, (dict, list)):
        return json.dumps(value, ensure_ascii=False)

    return str(value)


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
                print(json.dumps(
                    value,
                    indent=4,
                    ensure_ascii=False
                ))

            else:
                print(f"  {format_value(value)}")

        return

    print(data)


async def run_test(session, tool_name, arguments, title):
    """Call a tool and display its result using shared functions."""

    print_section(title)

    try:
        result = await session.call_tool(
            tool_name,
            arguments
        )

        data = get_result_data(result)
        print_data(data)

        return data

    except Exception as error:
        print(f"TEST FAILED: {error}")
        return None


async def main():

    server_params = StdioServerParameters(
        command=r".venv\Scripts\python.exe",
        args=["mcp_server.py"]
    )

    async with stdio_client(server_params) as (read, write):

        async with ClientSession(read, write) as session:

            await session.initialize()

            print("\nMCP CONNECTION SUCCESSFUL!")

            # 1. List available tools.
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

            # 3. List views.
            await run_test(
                session,
                "list_views",
                {},
                "DATABASE VIEWS"
            )

            # View definition test.
            await run_test(
                session,
                "get_view_definition",
                {"view_name": "YOUR_VIEW_NAME"},
                "VIEW SQL DEFINITION"
            )

            # 4. List tables.
            await run_test(
                session,
                "list_tables",
                {},
                "DATABASE TABLES"
            )

            # 5. Table structure.
            await run_test(
                session,
                "get_table_structure",
                {"table_name": "EMPLOYEES"},
                "EMPLOYEES TABLE STRUCTURE"
            )

            # 6. Table relationships.
            await run_test(
                session,
                "get_table_relationships",
                {"table_name": "EMPLOYEES"},
                "EMPLOYEES TABLE RELATIONSHIPS"
            )

            # 7. Schema search.
            await run_test(
                session,
                "search_schema",
                {"keyword": "employee salary"},
                "SCHEMA SEARCH RESULTS"
            )

            # 8. Read-only SQL execution.
            await run_test(
                session,
                "execute_readonly_sql",
                {
                    "sql": """
                        SELECT TABLE_NAME, NUM_ROWS
                        FROM USER_TABLES
                        ORDER BY TABLE_NAME
                    """
                },
                "READ-ONLY SQL TEST"
            )

            # 9. Test blocked SQL.
            print_section("READ-ONLY SECURITY TEST")

            result = await session.call_tool(
                "execute_readonly_sql",
                {
                    "sql": "DELETE FROM EMPLOYEES"
                }
            )

            if result.isError:
                print("SUCCESS: DELETE statement was rejected.")
            else:
                print("WARNING: DELETE statement was not rejected.")
                print_data(get_result_data(result))

            # 10. Multiple-table schema context.
            await run_test(
                session,
                "get_schema_context",
                {
                    "table_names": [
                        "EMPLOYEES",
                        "DEPARTMENTS",
                        "YOUR_VIEW_NAME"
                    ]
                },
                "SCHEMA CONTEXT: TABLES AND VIEWS"
            )

            print_section("ALL TESTS COMPLETED")


if __name__ == "__main__":
    asyncio.run(main())
