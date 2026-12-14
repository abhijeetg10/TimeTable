import re

path = 'backend/app/static/manual_creation.html'
with open(path, 'r', encoding='utf-8') as f:
    text = f.read()

text = re.sub(r'placeholder=["\']CI304["\']', 'placeholder="SUB101"', text)
text = re.sub(r'placeholder=["\']e\.g\.\s*CI3042,\s*CI328["\']', 'placeholder="e.g. SUB101, LAB201"', text)

with open(path, 'w', encoding='utf-8') as f:
    f.write(text)
print('Cleaned manual_creation.html')
