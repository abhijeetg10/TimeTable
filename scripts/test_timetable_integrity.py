"""
=============================================================================
TIMETABLE INTEGRITY & ZERO-COLLISION AUDIT TOOL
Rajarambapu Institute of Technology (RIT) – Intelligent Timetable Generator
=============================================================================
Usage: python scripts/test_timetable_integrity.py
Audits the latest generated timetable against all institutional constraints.
=============================================================================
"""
import sys
import os

# Ensure backend path is available
backend_path = os.path.abspath(os.path.join(os.path.dirname(__file__), '..', 'backend'))
if backend_path not in sys.path:
    sys.path.insert(0, backend_path)

from app.core.database import SessionLocal
from app.models import TimetableVersion
from app.validator.integrity_auditor import TimetableIntegrityAuditor


def main():
    print("=" * 80)
    print("  RIT TIMETABLE MATHEMATICAL ZERO-COLLISION AUDIT")
    print("=" * 80)

    db = SessionLocal()
    try:
        latest_v = db.query(TimetableVersion).order_by(TimetableVersion.id.desc()).first()
        if not latest_v:
            print("No timetable versions found to test.")
            sys.exit(1)
        
        auditor = TimetableIntegrityAuditor(db, latest_v.id)
        report = auditor.run_exhaustive_audit()

        print(f"\n[TARGET] Timetable Version #{report['version_number']} (ID: {report['version_id']})")
        print(f"[TOTAL SESSIONS] {report['total_sessions']} scheduled sessions audited\n")

        for key, check in report["checks"].items():
            icon = "PASS" if check["passed"] else "FAIL"
            print(f"  [{icon}] | {check['name']:<45} : {check['count']} conflicts")

        print("\n" + "-" * 80)
        if report["all_passed"]:
            print("  VERDICT: 100% COLLISION-FREE TIMETABLE GUARANTEED")
            print("  Zero faculty, classroom, student cohort, or batch overlaps.")
            print("  All protected institutional breaks and locked slots preserved.")
        else:
            print(f"  VERDICT: AUDIT FAILED WITH {report['total_violations']} VIOLATIONS")
            for line in report["violations_summary"]:
                print(f"   - {line}")
        print("-" * 80 + "\n")

        sys.exit(0 if report["all_passed"] else 1)
    finally:
        db.close()


if __name__ == "__main__":
    main()

