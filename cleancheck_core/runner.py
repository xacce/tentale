import glob
import json
import os
import re
import subprocess
from functools import lru_cache
from pathlib import Path

from .manifest import expand, git, inside, load_yaml, mapping


def load_checks(project):
    checks = {}
    local = project.config.get("checks", [])
    sources = [("local", project.root, project.root, local)]
    for name, spec in project.bundles.items():
        directory, bundle, data = project.bundle(name, spec)
        sources.append((name, directory, data, bundle.get("checks")))
    for namespace, directory, data, paths in sources:
        if not isinstance(paths, list):
            raise ValueError(f"{namespace}: checks must be a list of manifest paths")
        for path in paths:
            manifest = inside(directory, path)
            check = load_yaml(manifest)
            identifier = check.get("id")
            if not isinstance(identifier, str) or not identifier or "/" in identifier:
                raise ValueError(f"{manifest}: expected a check id without a slash")
            name = f"{namespace}/{identifier}"
            if name in checks:
                raise ValueError(f"{name}: duplicate check")
            checks[name] = (check, manifest.parent, directory, data)
    return checks


def selected_files(root, revision):
    tracked = git(root, "ls-files", "-z", "--cached")
    untracked = git(root, "ls-files", "-z", "--others", "--exclude-standard")
    candidates = tracked.split("\0") + untracked.split("\0")
    files = sorted({path for path in candidates if path and not path.startswith(".cleancheck/")
                    and (root / path).is_file()
                    and (root / path).resolve().is_relative_to(root.resolve())})
    if revision is None:
        return files, files
    base = git(root, "rev-parse", "--verify", "--end-of-options", revision + "^{commit}").strip()
    diff = git(root, "diff", "--no-renames", "--name-only", "-z", base, "--")
    changed = set(diff.split("\0")) | set(untracked.split("\0"))
    return files, [path for path in files if path in changed]


def string_list(value, field):
    if not isinstance(value, list) or not all(isinstance(item, str) and item for item in value):
        raise ValueError(f"{field} must be a list of non-empty strings")
    return value


def matches(path, patterns):
    return any(glob_pattern(pattern).match(path) for pattern in patterns)


@lru_cache(maxsize=256)
def glob_pattern(pattern):
    return re.compile(glob.translate(pattern, recursive=True, include_hidden=True, seps="/"))


def run(project, revision):
    checks = load_checks(project)
    overrides = mapping(project.config.get("overrides", {}), "overrides")
    unknown = set(overrides) - set(checks)
    if unknown:
        raise ValueError(f"unknown check overrides: {', '.join(sorted(unknown))}")
    files, changed = selected_files(project.root, revision)
    results = []
    for name, (check, directory, bundle, data) in checks.items():
        override = mapping(overrides.get(name, {}), name)
        try:
            if not override.get("enabled", check.get("enabled", True)):
                outcome = {"status": "disabled", "findings": []}
            else:
                outcome = execute(project.root, check, override, directory, bundle, data, files, changed)
        except (OSError, ValueError, subprocess.TimeoutExpired) as error:
            outcome = {"status": "failed", "findings": [], "error": str(error)}
        results.append({"check": name, **outcome})
    return {"protocol": 1, "checks": results}


def execute(root, check, override, directory, bundle, data, files, changed):
    if check.get("protocol") != 1:
        raise ValueError("unsupported check protocol")
    scope = check.get("scope")
    if scope not in ("files", "project"):
        raise ValueError("scope must be files or project")
    includes = string_list(check.get("include", ["**/*"]), "include")
    excludes = [*string_list(check.get("exclude", []), "exclude"),
                *string_list(override.get("exclude", []), "override exclude")]
    matched = [path for path in (files if scope == "project" else changed)
               if matches(path, includes) and not matches(path, excludes)]
    if not matched and scope == "files":
        return {"status": "skipped", "findings": []}
    settings = {**mapping(check.get("settings", {}), "settings"),
                **mapping(override.get("settings", {}), "override settings")}
    command = string_list(check.get("command"), "command")
    if not command:
        raise ValueError("command must contain an executable")
    if Path(command[0]).suffix.lower() in (".cmd", ".bat"):
        raise ValueError("use an executable or an explicit script interpreter")
    timeout = override.get("timeout_seconds", check.get("timeout_seconds", 120))
    if type(timeout) is not int or timeout < 1:
        raise ValueError("timeout_seconds must be a positive integer")
    request = {
        "protocol": 1, "root": str(root), "scope": scope, "files": matched,
        "changed_files": [path for path in changed if matches(path, includes)
                          and not matches(path, excludes)],
        "settings": settings,
    }
    execution = subprocess.run(
        expand(command, directory, bundle, data), cwd=root, input=json.dumps(request), capture_output=True,
        encoding="utf-8", timeout=timeout, env={**os.environ, "PYTHONDONTWRITEBYTECODE": "1"},
    )
    if execution.returncode:
        message = execution.stderr.strip() or execution.stdout.strip() or "no error message"
        raise ValueError(f"checker exited {execution.returncode}: {message[-4000:]}")
    response = mapping(json.loads(execution.stdout), "response")
    if response.get("protocol") != 1 or not isinstance(response.get("findings"), list):
        raise ValueError("expected protocol 1 and a findings list")
    findings = response["findings"]
    for finding in findings:
        validate_finding(root, finding)
    return {"status": "completed", "findings": findings}


def validate_finding(root, finding):
    mapping(finding, "finding")
    if not all(isinstance(finding.get(key), str) and finding[key].strip()
               for key in ("rule", "message", "severity")):
        raise ValueError("each finding needs rule, message and severity")
    if finding["severity"] not in ("error", "warning", "note"):
        raise ValueError("invalid finding severity")
    if "location" in finding:
        validate_location(root, finding["location"])
    related = finding.get("related", [])
    if not isinstance(related, list):
        raise ValueError("related locations must be a list")
    for location in related:
        validate_location(root, location)


def validate_location(root, location):
    mapping(location, "location")
    inside(root, location.get("file"))
    for field in ("line", "column", "end_line"):
        if field in location and (type(location[field]) is not int or location[field] < 1):
            raise ValueError(f"{field} must be a positive integer")
    if "end_line" in location and location["end_line"] < location.get("line", 1):
        raise ValueError("end_line is before line")
