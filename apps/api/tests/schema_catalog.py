"""What a migrated schema holds, for the migration checks in conftest and test_migration_cycle."""

import psycopg

# Every kind of object a migration can create in its schema, as (catalog, name) pairs.
SCHEMA_OBJECTS = """
    SELECT 'pg_class' AS catalog, relname || ':' || relkind::text AS name FROM pg_class
        WHERE relnamespace = current_schema()::regnamespace
    UNION ALL SELECT 'pg_proc', proname || '(' || pg_get_function_identity_arguments(oid) || ')'
        FROM pg_proc WHERE pronamespace = current_schema()::regnamespace
    UNION ALL SELECT 'pg_type', typname FROM pg_type
        WHERE typnamespace = current_schema()::regnamespace
    UNION ALL SELECT 'pg_constraint', conname FROM pg_constraint
        WHERE connamespace = current_schema()::regnamespace
    UNION ALL SELECT 'pg_trigger', tgname FROM pg_trigger
        JOIN pg_class ON pg_class.oid = tgrelid
        WHERE relnamespace = current_schema()::regnamespace AND NOT tgisinternal
    UNION ALL SELECT 'pg_policy', polname FROM pg_policy
        JOIN pg_class ON pg_class.oid = polrelid
        WHERE relnamespace = current_schema()::regnamespace
    UNION ALL SELECT 'pg_operator', oprname FROM pg_operator
        WHERE oprnamespace = current_schema()::regnamespace
    UNION ALL SELECT 'pg_collation', collname FROM pg_collation
        WHERE collnamespace = current_schema()::regnamespace
    UNION ALL SELECT 'pg_extension', extname FROM pg_extension
        WHERE extnamespace = current_schema()::regnamespace
    UNION ALL SELECT 'pg_default_acl', defaclobjtype::text FROM pg_default_acl
        WHERE defaclnamespace = current_schema()::regnamespace
"""
# What `alembic downgrade base` leaves: its own version table, with its key and row types.
BASE_SCHEMA = {
    ("pg_class", "alembic_version:r"),
    ("pg_class", "alembic_version_pkc:i"),
    ("pg_constraint", "alembic_version_pkc"),
    ("pg_type", "_alembic_version"),
    ("pg_type", "alembic_version"),
}


def schema_objects(url):
    """A plain connection on purpose: the checkpoint store refuses a database marked hosted."""
    with psycopg.connect(url) as conn:
        return set(conn.execute(SCHEMA_OBJECTS).fetchall())
