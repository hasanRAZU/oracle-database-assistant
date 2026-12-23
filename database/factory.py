
from database.oracle_adapter import OracleAdapter


def get_database_adapter():
    """
    Return the database adapter based on DB_TYPE.
    """

    import config

    db_type = config.DB_TYPE.lower()

    if db_type == "oracle":
        return OracleAdapter()

    raise ValueError(
        f"Unsupported database type: {db_type}"
    )


    def get_schema_table_relationships(
        self,
        schema_name: str,
        table_name: str
    ) -> list:
        """
        Retrieve relationships for a table across accessible schemas.
        """
        raise NotImplementedError(
            "Schema relationship discovery is not supported by this adapter."
        )