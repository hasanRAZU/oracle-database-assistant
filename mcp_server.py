
from mcp.server.fastmcp import FastMCP

from database.factory import get_database_adapter


# Initialize MCP server
mcp = FastMCP("Oracle Database Assistant")

# Initialize database adapter
db = get_database_adapter()


@mcp.tool()
def get_database_info() -> dict:
    """
    Get information about the connected Oracle database session.

    Returns:
    - Database name
    - Connected database user
    - Current schema
    - Database server date

    Use this tool when database identity, session information,
    or the current database environment needs to be verified.
    """
    return db.get_database_info()


@mcp.tool()
def list_tables() -> list:
    """
    List tables available in the current Oracle schema.

    Returns table names from live database metadata.

    Use this tool when the available tables need to be discovered
    or when a broad overview of the schema is useful.

    This tool retrieves metadata only, not table records.
    """
    return db.list_tables()


@mcp.tool()
def list_views() -> list:
    """
    List views available in the current Oracle schema.

    Returns view names from live database metadata.

    Use this tool when identifying existing views that may
    contain relevant data or business logic.

    This tool retrieves metadata only, not view records.
    """
    return db.list_views()


@mcp.tool()
def list_schemas() -> list:
    """
    Discover Oracle schemas containing objects accessible
    to the connected database user.

    Returns schema names and their accessible object counts.
    Use this tool when discovering database schemas.
    """
    return db.list_schemas()


@mcp.tool()
def list_schema_objects(schema_name: str) -> list:
    """
    List database objects accessible in a specified Oracle schema.

    Args:
        schema_name: Name of the Oracle schema.

    Returns object owner, name, type, and status.
    Use this tool to explore tables, views, indexes,
    procedures, packages, and other database objects.
    """
    return db.list_schema_objects(schema_name)




@mcp.tool()
def get_table_structure(table_name: str) -> list:
    """
    Retrieve the column structure of a specified table.

    Args:
        table_name: Oracle table name.

    Returns column metadata, including column names,
    data types, lengths, precision, scale, and nullability
    where available.

    Use this tool when the columns or data types of a table
    need to be inspected.

    This tool retrieves metadata only, not table records.
    """
    return db.get_table_structure(table_name)


@mcp.tool()
def list_schema_tables(schema_name: str) -> list:
    """
    List tables accessible in a specified Oracle schema.

    Args:
        schema_name: Oracle schema owner.

    Returns table names and available table statistics.
    """
    return db.list_schema_tables(schema_name)


@mcp.tool()
def get_schema_table_structure(
    schema_name: str,
    table_name: str
) -> list:
    """
    Retrieve detailed column metadata for a table
    in a specified Oracle schema.

    Args:
        schema_name: Oracle schema owner.
        table_name: Oracle table name.

    Returns column names, data types, lengths, precision,
    scale, nullability, and hidden/virtual column indicators.
    """
    return db.get_schema_table_structure(
        schema_name,
        table_name
    )


@mcp.tool()
def get_table_relationships(table_name: str) -> list:
    """
    Retrieve foreign-key relationships involving a specified table.

    Args:
        table_name: Oracle table name.

    Returns relationship metadata identifying related tables
    and the columns used in foreign-key constraints.

    Use this tool when understanding table relationships,
    identifying possible JOIN conditions, or tracing
    dependencies between tables.

    For composite foreign keys, consider every column
    belonging to the constraint.

    Do not assume relationships based only on similar
    column names.

    This tool retrieves metadata only, not table records.
    """
    return db.get_table_relationships(table_name)


@mcp.tool()
def get_schema_table_relationships(
    schema_name: str,
    table_name: str
) -> list:
    """
    Retrieve foreign-key relationships involving a table
    across accessible Oracle schemas.

    Args:
        schema_name: Oracle schema owner of the requested table.
        table_name: Oracle table name.

    Returns grouped parent-child relationships,
    column mappings, relationship direction,
    and constraint properties.
    """
    return db.get_schema_table_relationships(
        schema_name,
        table_name
    )


@mcp.tool()
def get_schema_table_constraints(
    schema_name: str,
    table_name: str
) -> list:
    """
    Retrieve all accessible constraint metadata for a table.

    Includes primary key, foreign key, unique, and check constraints.

    Args:
        schema_name: Oracle schema owner.
        table_name: Oracle table name.

    Returns constraint definitions, participating columns,
    referenced columns, validation status, and other properties.
    """
    return db.get_schema_table_constraints(
        schema_name,
        table_name
    )

@mcp.tool()
def get_schema_table_indexes(
    schema_name: str,
    table_name: str
) -> list:
    """
    Retrieve index metadata for a table in a specified schema.

    Includes index names, types, uniqueness, status,
    visibility, tablespace, and indexed columns.

    Supports composite indexes.

    Args:
        schema_name: Oracle schema owner.
        table_name: Oracle table name.
    """
    return db.get_schema_table_indexes(
        schema_name,
        table_name
    )


@mcp.tool()
def search_schema(keyword: str) -> list:
    """
    Search live Oracle schema metadata using a keyword.

    Args:
        keyword: A meaningful search term, business concept,
                 table name, column name, or combination of terms.

    Returns matching tables and columns from the current schema.

    Use this tool whenever database objects need to be discovered
    from a natural-language question or an unfamiliar requirement.

    You may search using different relevant keywords when
    a question involves multiple concepts.

    Use the results to identify potentially relevant tables,
    views, and columns. Retrieve additional metadata when needed
    before generating SQL.

    This tool searches metadata only. It does not retrieve
    table records or execute SQL.

    There is no fixed list of supported business questions.
    Search terms should be selected according to the user's
    actual question.
    """
    return db.search_schema(keyword)


@mcp.tool()
def get_schema_context(table_names: list[str]) -> dict:
    """
    Retrieve detailed live Oracle metadata for selected tables and views.

    Args:
        table_names: A list of Oracle table or view names.

    Returns available metadata, including:
        - Object types
        - Column names and data types
        - Column nullability
        - Primary key constraints
        - Unique constraints
        - Complete composite constraints
        - Foreign-key relationships
        - Referenced tables and columns
        - View SQL definitions

    Use this tool whenever more detailed information is needed
    to understand database objects or construct accurate SQL.

    The selected objects may be identified through schema searches,
    table/view listings, or information already available
    from previous tool results.

    Important:
    - Use actual column names returned by the database.
    - Respect complete composite primary and foreign keys.
    - Use actual foreign-key metadata to determine JOIN conditions.
    - Do not invent relationships based on similar column names.
    - Related tables may appear in relationship metadata even
      if they were not explicitly included in the input list.

    This tool retrieves schema metadata, not table records.
    """
    return db.get_schema_context(table_names)


@mcp.tool()
def get_view_definition(view_name: str) -> dict:
    """
    Retrieve the SQL definition of an Oracle view.

    Args:
        view_name: Oracle view name.

    Returns the view's SQL definition when available.

    Use this tool when understanding the logic behind an existing
    view, including its source tables, joins, filters, and expressions.

    This can help determine whether an existing view can be used
    instead of constructing a new query from underlying tables.
    """
    return db.get_view_definition(view_name)


@mcp.tool()
def execute_readonly_sql(sql: str) -> list:
    """
    Execute one read-only Oracle SQL query and return its results.

    Args:
        sql: A single Oracle SELECT statement or WITH ... SELECT query.

    Execution restrictions:
    - Only SELECT and WITH ... SELECT queries are permitted.
    - Multiple SQL statements are not permitted.
    - SELECT FOR UPDATE is not permitted.
    - Restricted Oracle packages are blocked by additional checks.
    - Results are limited to a maximum of 1,000 fetched rows.

    Use this tool only when the user explicitly requests query execution
    or asks to retrieve actual database records.

    Do not execute a generated query automatically just because
    the user asks for SQL.

    Before execution:
    - Verify table and column names against available metadata.
    - Verify JOIN conditions against actual relationships.
    - Ensure the SQL uses Oracle syntax.
    - Explain the query when appropriate.

    This tool is intended for read-only data retrieval.
    """
    return db.execute_readonly_sql(sql)



@mcp.tool()
def get_sql_execution_statistics() -> dict:
    """
    Get SQL execution statistics from the Oracle database assistant.

    Returns:
    - Total SQL executions
    - Successful executions
    - Failed executions
    - Average execution time
    - Slowest execution time
    - Total rows returned
    """
    return db.get_sql_execution_statistics()


@mcp.tool()
def get_sql_execution_history(limit: int = 50) -> dict:
    """
    Retrieve recent SQL execution history.

    Args:
        limit: Maximum number of execution records to return.

    Returns:
        Recent SQL execution records, newest first.
    """

    return db.get_sql_execution_history(limit=limit)


if __name__ == "__main__":
    try:
        mcp.run()
    finally:
        db.close()
