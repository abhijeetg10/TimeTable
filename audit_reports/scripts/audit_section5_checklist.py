import os
import sys
import subprocess
import shutil

print("=== CHECK 1: Production DB & PostgreSQL Compatibility ===")
# Check for SQLite-specific keywords across all models and core
sqlite_specific = []
for root, dirs, files in os.walk('backend/app'):
    for f in files:
        if f.endswith('.py'):
            fp = os.path.join(root, f)
            with open(fp, encoding='utf-8') as src:
                txt = src.read()
                if 'check_same_thread' in txt or 'PRAGMA' in txt or 'sqlite' in txt.lower():
                    sqlite_specific.append((fp, [l for l in txt.splitlines() if 'sqlite' in l.lower() or 'pragma' in l.lower() or 'check_same_thread' in l.lower()]))

print(f"SQLite specific code references: {len(sqlite_specific)}")
for fp, lines in sqlite_specific:
    print(f"  {fp}: {lines[:2]}")

print("\n=== CHECK 2: Dockerfile & Deploy Config ===")
dockerfile_exists = os.path.exists('Dockerfile') or os.path.exists('backend/Dockerfile')
compose_exists = os.path.exists('docker-compose.yml') or os.path.exists('docker-compose.yaml')
print(f"Dockerfile exists: {dockerfile_exists}")
print(f"docker-compose exists: {compose_exists}")

print("\n=== CHECK 3: Frontend Production Build ===")
if os.path.exists('frontend/package.json'):
    # Check if node/npm exists and run build or check components
    app_dir_exists = os.path.exists('frontend/app') or os.path.exists('frontend/src') or os.path.exists('frontend/pages')
    print(f"Frontend source code directory (app/src/pages) exists: {app_dir_exists}")
    res = subprocess.run(['npm', 'run', 'build'], cwd='frontend', capture_output=True, text=True, shell=True)
    print("npm run build return code:", res.returncode)
    print("npm run build output:", res.stdout[:200] if res.stdout else res.stderr[:200])

print("\n=== CHECK 4: Git Secrets Scan ===")
try:
    res = subprocess.run(['git', 'log', '-S', 'GEMINI_API_KEY', '--oneline'], capture_output=True, text=True)
    print("Git commits touching GEMINI_API_KEY:")
    print(res.stdout.strip() if res.stdout else "None")
except Exception as e:
    print("Git log error:", e)

print("\n=== CHECK 5: Dependency Vulnerability Scan ===")
try:
    res = subprocess.run(['pip', 'audit'], capture_output=True, text=True, shell=True)
    print("pip-audit output:")
    print(res.stdout if res.stdout else res.stderr)
except Exception as e:
    print("pip-audit failed/not installed:", e)

print("\n=== CHECK 6: Formula Injection Test ===")
# Test Excel parser behavior with formula cells e.g. =1+1, =cmd|' /C calc'!A0
import openpyxl
from io import BytesIO

wb = openpyxl.Workbook()
ws = wb.active
ws.title = "lOADSHEET"
ws.cell(7, 1, "S. No")
ws.cell(7, 4, "Faculty")
ws.cell(7, 5, "Subject")
ws.cell(7, 6, "Course Code")
ws.cell(8, 1, 1)
ws.cell(8, 4, "=SUM(1,2)") # formula injection in faculty name
ws.cell(8, 5, "=CMD|' /C calc'!A0") # DDE command injection
ws.cell(8, 6, "CI9999")

inj_stream = BytesIO()
wb.save(inj_stream)
inj_bytes = inj_stream.getvalue()

wb_read = openpyxl.load_workbook(BytesIO(inj_bytes), data_only=False)
ws_read = wb_read["lOADSHEET"]
print("Raw formula read (data_only=False):", ws_read.cell(8, 4).value, ws_read.cell(8, 5).value)
wb_read_data = openpyxl.load_workbook(BytesIO(inj_bytes), data_only=True)
ws_read_data = wb_read_data["lOADSHEET"]
print("Data-only formula read (data_only=True):", ws_read_data.cell(8, 4).value, ws_read_data.cell(8, 5).value)
