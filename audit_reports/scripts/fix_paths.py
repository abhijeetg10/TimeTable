from pathlib import Path
import os

test_dir = Path('backend/tests')
for f in test_dir.glob('test_*.py'):
    txt = f.read_text(encoding='utf-8')
    changed = False
    if 'sys.path.insert(0, "d:/TT/backend")' in txt:
        txt = txt.replace(
            'sys.path.insert(0, "d:/TT/backend")',
            'from pathlib import Path\nsys.path.insert(0, str(Path(__file__).resolve().parent.parent))'
        )
        changed = True
    if '"d:/TT/Load Sheet.xlsx"' in txt:
        txt = txt.replace(
            '"d:/TT/Load Sheet.xlsx"',
            'str(Path(__file__).resolve().parent.parent.parent / "Load Sheet.xlsx")'
        )
        changed = True
    if changed:
        f.write_text(txt, encoding='utf-8')
        print(f"Updated paths in {f.name}")
