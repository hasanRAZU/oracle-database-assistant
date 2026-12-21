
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
