import json
import sys
from pathlib import Path


request = json.load(sys.stdin)
root = Path(request["root"])
allowed = request["settings"].get("allowed_directory", "notes/")
findings = []
for relative in request["files"]:
    if relative.startswith(allowed):
        continue
    for line, text in enumerate((root / relative).read_text(encoding="utf-8").splitlines(), 1):
        if text.startswith("TODO:"):
            findings.append({
                "rule": "root-todo",
                "severity": "warning",
                "message": f"Put standalone TODOs under {allowed}",
                "location": {"file": relative, "line": line, "column": 1},
            })
print(json.dumps({"protocol": 1, "findings": findings}))
