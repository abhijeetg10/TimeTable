"""
Database Initialization Script
Creates all tables defined in app.models and validates schema integrity.
Usage: python scripts/init_db.py
"""
import sys
import os

backend_path = os.path.abspath(os.path.join(os.path.dirname(__file__), '..', 'backend'))
if backend_path not in sys.path:
    sys.path.insert(0, backend_path)

from app.core.database import engine, Base
import app.models
from sqlalchemy import text, inspect

Base.metadata.create_all(bind=engine)
insp = inspect(engine)

for tbl in ['timetable_versions', 'course_offerings', 'teaching_allocations', 'scheduling_requirements']:
    if tbl in insp.get_table_names():
        cols = [c['name'] for c in insp.get_columns(tbl)]
        if 'project_id' not in cols:
            with engine.connect() as conn:
                conn.execute(text(f"ALTER TABLE {tbl} ADD COLUMN project_id INTEGER REFERENCES timetable_projects(id)"))
                conn.commit()
            print(f"Added project_id column to {tbl}.")

print("Tables in DB:", insp.get_table_names())

