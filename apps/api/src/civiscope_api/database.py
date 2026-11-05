"""Database connectivity check. The project has no schema yet, so this is all the API needs."""

import logging

import psycopg

logger = logging.getLogger(__name__)


def check_database(database_url: str, timeout_seconds: int) -> bool:
    """Return True if a connection can be opened and answers a trivial query."""
    try:
        with psycopg.connect(database_url, connect_timeout=timeout_seconds) as connection:
            connection.execute("SELECT 1")
    except psycopg.Error as error:
        # Log the error type only: messages can include connection details.
        logger.warning("Database readiness check failed: %s", type(error).__name__)
        return False
    return True
