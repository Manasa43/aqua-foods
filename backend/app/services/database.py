import os
from ..database.connection import connect


def get_db_connection():
    """Create a database connection using the environment configuration."""
    return connect({"DATABASE_URL": os.getenv("DATABASE_URL")})
