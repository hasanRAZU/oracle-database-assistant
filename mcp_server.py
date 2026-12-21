
from mcp.server.fastmcp import FastMCP

from database.factory import get_database_adapter



# MCP server
mcp = FastMCP("Database Assistant")

# Initialize database adapter
db = get_database_adapter()


@mcp.tool()
def get_database_info() -> dict:
    """Get database name, session user, schema, and server date."""
    return db.get_database_info()


@mcp.tool()
def list_tables() -> list:
    """List tables in the current database schema."""
    return db.list_tables()


@mcp.tool()
def list_views() -> list:
    """List views in the current database schema."""
    return db.list_views()


@mcp.tool()
def get_table_structure(table_name: str) -> list:
    """Get column definitions for a table."""
    return db.get_table_structure(table_name)


@mcp.tool()
def get_table_relationships(table_name: str) -> list:
    """Get foreign-key relationships involving a table."""
    return db.get_table_relationships(table_name)


@mcp.tool()
def search_schema(keyword: str) -> list:
    """Search table and column names in the current schema."""
    return db.search_schema(keyword)


@mcp.tool()
def get_schema_context(table_names: list[str]) -> dict:
    """Get complete schema context for multiple tables and views."""
    return db.get_schema_context(table_names)


@mcp.tool()
def get_view_definition(view_name: str) -> dict:
    """Retrieve the SQL definition of a view."""
    return db.get_view_definition(view_name)


@mcp.tool()
def execute_readonly_sql(sql: str) -> list:
    """Execute a read-only SQL query and return its results."""
    return db.execute_readonly_sql(sql)


if __name__ == "__main__":
    try:
        mcp.run()
    finally:
        db.close()
