import json
import re
import subprocess
import sys
import tempfile
from pathlib import Path

MSBUILD = re.compile(
    r"^(?:(?P<file>.+?)\((?P<line>\d+),(?P<column>\d+)(?:,\d+,\d+)?\)\s*:\s*"
    r"|.+?\s*:\s*)?(?P<severity>error|warning)\s+(?P<rule>[\w-]+):\s*(?P<message>.+)$"
)
SLANG = re.compile(
    r"^(?P<file>.+?)\((?P<line>\d+)(?:,(?P<column>\d+))?\)\s*:\s*"
    r"(?P<severity>error|warning)\s*(?P<rule>[\w-]*):\s*(?P<message>.+)$"
)
SLANG_HEADER = re.compile(r"^(error|warning)\[([^]]+)\]:\s*(.+)$")
SLANG_LOCATION = re.compile(r"^\s*-->\s+(.+):(\d+):(\d+)\s*$")


def location(root, file, line, column):
    path = (root / file).resolve()
    if not path.is_relative_to(root):
        return {}
    result = {"file": path.relative_to(root).as_posix(), "line": int(line)}
    if column:
        result["column"] = int(column)
    return {"location": result}


def cargo_findings(root, output):
    for line in output.splitlines():
        try:
            event = json.loads(line)
        except ValueError:
            continue
        if not isinstance(event, dict) or event.get("reason") != "compiler-message":
            continue
        message = event["message"]
        severity = message["level"]
        if severity not in ("warning", "error"):
            continue
        span = next((span for span in message["spans"] if span["is_primary"]), None)
        position = (location(root, span["file_name"], span["line_start"], span["column_start"])
                    if span else {})
        rule = (message.get("code") or {}).get("code") or "clippy"
        yield {"rule": rule, "severity": severity, "message": message["message"], **position}


def text_findings(root, output, pattern, fallback):
    seen = set()
    for line in output.splitlines():
        match = pattern.match(line.strip())
        if not match:
            continue
        item = match.groupdict()
        message = re.sub(r" \[[^\]]+\.(?:csproj|sln|slnx)\]$", "", item["message"])
        key = (item["file"], item["line"], item["column"], item["rule"], message)
        if key in seen:
            continue
        seen.add(key)
        position = (location(root, item["file"], item["line"], item["column"])
                    if item["file"] else {})
        yield {"rule": item["rule"] or fallback, "severity": item["severity"],
               "message": message, **position}


def slang_findings(root, output):
    yield from text_findings(root, output, SLANG, "slangc")
    current = None
    for line in output.splitlines():
        header = SLANG_HEADER.match(line)
        if header:
            if current is not None:
                yield current
            severity, rule, message = header.groups()
            current = {"rule": rule, "severity": severity, "message": message}
            continue
        position = SLANG_LOCATION.match(line)
        if current is not None and position:
            current.update(location(root, *position.groups()))
            yield current
            current = None
    if current is not None:
        yield current


def main():
    request = json.load(sys.stdin)
    root = Path(request["root"]).resolve()
    language = sys.argv[1]
    command = {"rust": ["cargo", "clippy", "--message-format=json"],
               "csharp": ["dotnet", "build", "--nologo", "--verbosity", "quiet"],
               "slang": ["slangc"]}[language]
    args = request["settings"].get("args", [])
    if not isinstance(args, list) or not all(isinstance(arg, str) for arg in args):
        raise SystemExit("settings.args must be a list of strings")
    if language == "slang" and not args:
        raise SystemExit("Configure Slang compiler arguments, including its source and target.")
    with tempfile.TemporaryDirectory() as output:
        argv = [arg.replace("{output}", str(Path(output) / "shader.spv")) for arg in args]
        execution = subprocess.run([*command, *argv], cwd=root, capture_output=True,
                                   encoding="utf-8", errors="replace")
    combined = execution.stdout + "\n" + execution.stderr
    if language == "rust":
        findings = list(cargo_findings(root, execution.stdout))
    elif language == "csharp":
        findings = list(text_findings(root, combined, MSBUILD, "dotnet"))
    else:
        findings = list(slang_findings(root, combined))
    if execution.returncode and not any(item["severity"] == "error" for item in findings):
        raise SystemExit(combined.strip()[-3000:] or f"{command[0]} exited {execution.returncode}")
    print(json.dumps({"protocol": 1, "findings": findings}))


if __name__ == "__main__":
    main()
