"""
Curriculum Normalization Pipeline Runner
Ingests the primary Load Sheet.xlsx and runs extraction into database.
Usage: python scripts/run_pipeline.py
"""
import sys
import os

backend_path = os.path.abspath(os.path.join(os.path.dirname(__file__), '..', 'backend'))
if backend_path not in sys.path:
    sys.path.insert(0, backend_path)

from app.core.database import SessionLocal, Base, engine
import app.models
from app.parser.excel_loader import run_normalization_pipeline
from app.models import VerificationFlag

excel_path = os.path.abspath(os.path.join(os.path.dirname(__file__), '..', 'Load Sheet.xlsx'))
if not os.path.exists(excel_path):
    print(f"Error: Load sheet not found at {excel_path}")
    sys.exit(1)

db = SessionLocal()
print(f"Running normalization pipeline from {excel_path}...")
result = run_normalization_pipeline(db, excel_path=excel_path)
print("Pipeline Result:")
for k, v in result.items():
    print(f"  {k}: {v}")

flags = db.query(VerificationFlag).all()
print(f"Total Verification Flags: {len(flags)}")
db.close()

