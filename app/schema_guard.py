"""Pre-create schema compatibility checks (no repair of unknown historical schemas)."""
from sqlalchemy import inspect

def affinity(declared):
    """SQLite affinity follows the documented order (INT before TEXT)."""
    declared = declared.upper()
    if 'INT' in declared:
        return 'INTEGER'
    if any(x in declared for x in ('CHAR', 'CLOB', 'TEXT')):
        return 'TEXT'
    if not declared or 'BLOB' in declared:
        return 'BLOB'
    if any(x in declared for x in ('REAL', 'FLOA', 'DOUB')):
        return 'REAL'
    return 'NUMERIC'


ADDITIVE = {'tasks': {'module_id', 'priority'}}


def check_schema(connection, metadata, *, allow_additive=True):
    inspector = inspect(connection)
    tables = set(inspector.get_table_names())
    views = set(inspector.get_view_names())
    problems = []
    for name, expected in sorted(metadata.tables.items()):
        if name in views:
            problems.append(f'{name}: view conflicts with table')
            continue
        if name not in tables:
            continue
        actual = {c['name'] for c in inspector.get_columns(name)}
        # Use raw declared types: reflection can normalize unknown SQLite types.
        quote = connection.dialect.identifier_preparer.quote_identifier(name)
        columns = {row[1]: row for row in connection.exec_driver_sql(f'PRAGMA table_info({quote})')}
        pk_index = any(row[3] == 'pk' for row in connection.exec_driver_sql(f'PRAGMA index_list({quote})'))
        for col in expected.columns:
            if col.name not in columns:
                continue
            row = columns[col.name]
            if affinity(row[2]) != affinity(col.type.compile(dialect=connection.dialect)):
                problems.append(f'{name}.{col.name}: incompatible type affinity')
            # SQLite INTEGER PRIMARY KEY has implicit non-null semantics even
            # when PRAGMA table_info returns notnull=0. Other PKs do not.
            implicit_pk = (row[2].upper() == 'INTEGER' and row[5] == 1
                           and len(expected.primary_key.columns) == 1 and not pk_index)
            if not col.nullable and not row[3] and not implicit_pk:
                problems.append(f'{name}.{col.name}: missing NOT NULL constraint')
        required = set(expected.columns.keys())
        missing = required - actual
        if allow_additive:
            missing -= ADDITIVE.get(name, set())
        if missing:
            problems.append(f'{name}: missing columns {", ".join(sorted(missing))}')
        actual_pk = inspector.get_pk_constraint(name).get('constrained_columns') or []
        if list(expected.primary_key.columns.keys()) != actual_pk:
            problems.append(f'{name}: incompatible primary key')
    if problems:
        raise RuntimeError('Database schema incompatible; restore or rehearse offline: ' + '; '.join(problems))


def initialize_schema(engine, metadata, migrate):
    # sqlite3 legacy transaction mode does not begin a transaction for DDL.
    # Explicitly acquire the write transaction before any inspection or DDL;
    # the callback must use this connection, not a second engine transaction.
    with engine.begin() as conn:
        conn.exec_driver_sql('BEGIN IMMEDIATE')
        check_schema(conn, metadata)
        metadata.create_all(bind=conn)
        migrate(conn)
        check_schema(conn, metadata, allow_additive=False)
        if conn.exec_driver_sql('PRAGMA quick_check').fetchall() != [('ok',)]:
            raise RuntimeError('Database integrity check failed after migration')
        if conn.exec_driver_sql('PRAGMA foreign_key_check').fetchone() is not None:
            raise RuntimeError('Database foreign key check failed after migration')
