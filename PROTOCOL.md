# Protocol 1

A check runs from the project root and receives one UTF-8 JSON object on stdin.

```json
{
  "protocol": 1,
  "root": "C:/work/project",
  "scope": "project",
  "files": ["src/a.slang", "src/b.slang"],
  "changed_files": ["src/a.slang"],
  "settings": {"max_complexity": 8}
}
```

Paths in both lists are project-relative and use forward slashes. With `scope: files`, both lists contain the selected files. With `scope: project`, `files` contains all matching project files and `changed_files` contains only the matching changed files. Without `--changed-from`, all files count as changed. File discovery uses Git and includes unignored untracked files.

The check exits zero and writes one JSON object with all findings on stdout. An empty list means the check completed without findings. Logs go to stderr. A nonzero exit means the check itself failed.

```json
{
  "protocol": 1,
  "findings": [
    {
      "rule": "duplicate-block",
      "severity": "warning",
      "message": "Same code block appears twice",
      "location": {"file": "src/a.slang", "line": 8, "column": 1, "end_line": 14},
      "related": [{"file": "src/b.slang", "line": 10}]
    }
  ]
}
```

`rule`, `severity` and `message` are required. Severity is `note`, `warning` or `error`. Locations are optional and project-relative. Line and column numbers are 1-based. `related` is optional and contains further locations.

## Check manifest

```yaml
id: quality
protocol: 1
command: ["{python}", "{check_dir}/check.py"]
scope: files
include: ["src/**/*.slang"]
exclude: ["**/generated/**"]
settings: {}
enabled: true
timeout_seconds: 120
```

`id`, `protocol`, `command` and `scope` are required. The rest are optional and the sample shows their defaults, except that `include` defaults to all files and `exclude` defaults to an empty list. Commands are executable-and-argument lists. The runner expands `{python}`, `{check_dir}`, `{bundle_dir}` and `{bundle_data}`. Overrides use the name under which the bundle was installed plus the check ID, such as `slang/quality`. Standalone local checks use `local/quality`. Overrides can change settings, add exclusion patterns, change the timeout or enable and disable the check.

## Bundle manifest

```yaml
version: 1.0.0
protocol: 1
checks:
  - quality.yml
```

Use the filename `bundle.yml` at the bundle root. Check manifests are relative to that directory. The optional `setup` mapping takes a `command` argument list and an `inputs` list of files that affect installation. The setup command runs on bundle installation in a writable data directory. Put generated dependencies there so checks can use `{bundle_data}` without modifying the checkout. The runner publishes the data directory after setup succeeds and reuses it until the command or its inputs change.
