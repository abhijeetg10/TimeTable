import os

for path in ['backend/app/parser/llm_loadsheet_extractor.py', 'backend/app/parser/pdf_loader.py']:
    with open(path, 'r', encoding='utf-8') as f:
        code = f.read()
    for idx in range(1, 5):
        code = code.replace(f'"I{idx}":', f'"B{idx}":')
    with open(path, 'w', encoding='utf-8') as f:
        f.write(code)
print('Updated batch keys to B1..B4 in llm and pdf loaders')
