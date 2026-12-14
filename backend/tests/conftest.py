import os
import shutil
import tempfile
from pathlib import Path
import pytest
from sqlalchemy import create_engine

# Resolve project paths
_TESTS_DIR = Path(__file__).resolve().parent
_BACKEND_DIR = _TESTS_DIR.parent
_PROJECT_ROOT = _BACKEND_DIR.parent
_SAMPLE_DATA_DIR = _PROJECT_ROOT / "sample_data"
_PROD_DB = _BACKEND_DIR / "timetable.db"
_TEMPLATE_DB = _SAMPLE_DATA_DIR / "timetable_template.db"
_SAMPLE_EXCEL = _SAMPLE_DATA_DIR / "Load Sheet.xlsx"

# Create a dedicated temporary directory for this test session
_iso_temp_dir = tempfile.mkdtemp(prefix="tt_test_iso_")
_iso_db_path = Path(_iso_temp_dir) / "test_isolated.db"
_iso_uploads_path = Path(_iso_temp_dir) / "test_uploads"
_iso_uploads_path.mkdir(parents=True, exist_ok=True)

# Seed test database from template if available, else from timetable.db
if _TEMPLATE_DB.exists():
    shutil.copy2(_TEMPLATE_DB, _iso_db_path)
elif _PROD_DB.exists():
    shutil.copy2(_PROD_DB, _iso_db_path)

# Enforce environment overrides for test isolation
os.environ["DATABASE_URL"] = f"sqlite:///{_iso_db_path.as_posix()}"
os.environ["UPLOAD_DIR"] = str(_iso_uploads_path)
if _SAMPLE_EXCEL.exists():
    os.environ["EXCEL_PATH"] = str(_SAMPLE_EXCEL)

# Configure app core settings
from app.core.config import settings
settings.DATABASE_URL = os.environ["DATABASE_URL"]
settings.UPLOAD_DIR = _iso_uploads_path
if _SAMPLE_EXCEL.exists():
    settings.DEFAULT_EXCEL_PATH = str(_SAMPLE_EXCEL)

# Rebind database engine and sessionmaker to isolated test database
import app.core.database as app_db
if hasattr(app_db, "engine") and app_db.engine is not None:
    app_db.engine.dispose()

app_db.engine = create_engine(
    settings.DATABASE_URL,
    connect_args={"check_same_thread": False},
    echo=False
)
app_db.SessionLocal.configure(bind=app_db.engine)


def pytest_sessionfinish(session, exitstatus):
    """Clean up isolated database engine and temporary directory on test completion."""
    try:
        if hasattr(app_db, "engine") and app_db.engine is not None:
            app_db.engine.dispose()
    except Exception:
        pass
    try:
        shutil.rmtree(_iso_temp_dir, ignore_errors=True)
    except Exception:
        pass
