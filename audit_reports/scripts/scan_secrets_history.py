import os
import subprocess
import re

print("=== SCANNING GIT HISTORY & REPOSITORY FOR SECRETS ===")

# Run git log -p to get all diffs
res = subprocess.run(['git', 'log', '-p', '--all'], capture_output=True, text=True, encoding='utf-8', errors='ignore')
log_content = res.stdout

patterns = [
    (r'(?i)(?:api[_-]?key|secret[_-]?key|access[_-]?token|password)[^=\n]*[=:,]\s*["\']([^"\']+)["\']', "Keyword Assignment"),
    (r'["\'](AIza[0-9A-Za-z-_]{35})["\']', "Google API Key"),
    (r'["\'](AQ\.[0-9A-Za-z-_]{20,})["\']', "Gemini Key format"),
    (r'["\'](ghp_[0-9a-zA-Z]{36})["\']', "GitHub Personal Token"),
    (r'-----BEGIN [A-Z ]+ PRIVATE KEY-----', "Private Key Header")
]

def mask_secret(s):
    if len(s) <= 8:
        return "***"
    return s[:4] + "..." + s[-4:]

ignore_tokens = {'your_', 'dummy', 'change_me', 'example', 'test', 'none'}

findings = []

for line in log_content.splitlines():
    if not (line.startswith('+') or line.startswith('-')):
        continue
    if line.startswith('+++') or line.startswith('---'):
        continue
    for pat, desc in patterns:
        for m in re.findall(pat, line):
            val = m if isinstance(m, str) else m[0]
            val_lower = val.lower()
            if any(dummy in val_lower for dummy in ignore_tokens) or len(val) < 8:
                continue
            findings.append((desc, mask_secret(val), "Git History"))

# Also scan working directory files
for root, dirs, files in os.walk('.'):
    if '.git' in root or '__pycache__' in root or 'audit_reports' in root:
        continue
    for f in files:
        if f.endswith(('.py', '.json', '.env', '.env.example', '.md', '.html', '.txt')):
            fp = os.path.join(root, f)
            try:
                with open(fp, encoding='utf-8', errors='ignore') as fh:
                    txt = fh.read()
                for pat, desc in patterns:
                    for m in re.findall(pat, txt):
                        val = m if isinstance(m, str) else m[0]
                        val_lower = val.lower()
                        if any(dummy in val_lower for dummy in ignore_tokens) or len(val) < 8:
                            continue
                        findings.append((f"{desc} in {fp}", mask_secret(val), "Current File"))
            except:
                pass

print(f"Total findings across git history & repo: {len(findings)}")
unique_findings = set((f[0], f[1]) for f in findings)
for desc, masked in sorted(unique_findings):
    print(f"  [{desc}]: {masked}")
