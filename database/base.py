
from abc import ABC, abstractmethod


class DatabaseAdapter(ABC):
    """
    Common interface for all supported database adapters.

    Every database adapter must implement these methods.
    """

    @abstractmethod
    def get_database_info(self) -> dict:
        pass

    @abstractmethod
    def list_tables(self) -> list:
        pass

    @abstractmethod
    def list_views(self) -> list:
        pass

    @abstractmethod
    def get_table_structure(self, table_name: str) -> list:
        pass

    @abstractmethod
    def get_table_relationships(self, table_name: str) -> list:
        pass

    @abstractmethod
    def search_schema(self, keyword: str) -> list:
        pass

    @abstractmethod
    def get_schema_context(self, table_names: list[str]) -> dict:
        pass

    @abstractmethod
    def get_view_definition(self, view_name: str) -> dict:
        pass

    @abstractmethod
    def execute_readonly_sql(self, sql: str) -> list:
        pass

    @abstractmethod
    def close(self):
        pass


    def list_schema_tables(self, schema_name: str) -> list:
        """
        List tables accessible in a specified schema.
        """
        raise NotImplementedError(
            "Schema table discovery is not supported by this adapter."
        )

    def get_schema_table_structure(
        self,
        schema_name: str,
        table_name: str
    ) -> list:
        """
        Retrieve column metadata for a table in a specified schema.
        """
        raise NotImplementedError(
            "Cross-schema table metadata is not supported by this adapter."
        )

    def get_schema_table_constraints(
        self,
        schema_name: str,
        table_name: str
    ) -> list:
        """
        Retrieve complete constraint metadata for a table.
        """
        raise NotImplementedError(
            "Schema constraint discovery is not supported by this adapter."
        )

    def get_schema_table_indexes(
        self,
        schema_name: str,
        table_name: str
    ) -> list:
        """
        Retrieve index metadata for a table in a specified schema.
        """
        raise NotImplementedError(
            "Index metadata discovery is not supported by this adapter."
        )