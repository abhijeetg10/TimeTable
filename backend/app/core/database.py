from sqlalchemy import create_engine, inspect, text
from sqlalchemy.orm import declarative_base, sessionmaker
from app.core.config import settings

connect_args = {}
if settings.DATABASE_URL.startswith("sqlite"):
    connect_args["check_same_thread"] = False

engine = create_engine(
    settings.DATABASE_URL,
    connect_args=connect_args,
    echo=False
)

SessionLocal = sessionmaker(autocommit=False, autoflush=False, bind=engine)

Base = declarative_base()

def sync_database_schema(target_engine=engine) -> None:
    """
    Ensures all ORM tables exist and adds any newly introduced nullable columns
    to existing databases (e.g. project_id columns added for multi-project scoping).
    """
    import app.models  # noqa: F401 - register all ORM models on Base.metadata
    Base.metadata.create_all(bind=target_engine)

    inspector = inspect(target_engine)
    existing_tables = set(inspector.get_table_names())
    dialect_name = target_engine.dialect.name

    with target_engine.begin() as conn:
        for table_name, table in Base.metadata.tables.items():
            if table_name not in existing_tables:
                continue
            existing_cols = {c["name"] for c in inspector.get_columns(table_name)}
            for col in table.columns:
                if col.name in existing_cols:
                    continue
                if not col.nullable:
                    continue
                col_type = col.type.compile(dialect=target_engine.dialect)
                conn.execute(text(f"ALTER TABLE {table_name} ADD COLUMN {col.name} {col_type}"))
                if col.index and dialect_name == "sqlite":
                    idx_name = f"ix_{table_name}_{col.name}"
                    conn.execute(text(f"CREATE INDEX IF NOT EXISTS {idx_name} ON {table_name} ({col.name})"))

def get_db():
    db = SessionLocal()
    try:
        yield db
    finally:
        db.close()

