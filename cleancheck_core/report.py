import json
from collections import Counter
from html import escape
from urllib.parse import quote

from .manifest import atomic_write

SEVERITY = {"note": 1, "warning": 2, "error": 3}


def exit_code(report, threshold):
    if any(check["status"] == "failed" for check in report["checks"]):
        return 2
    return int(any(SEVERITY[finding["severity"]] >= SEVERITY[threshold]
                   for check in report["checks"] for finding in check["findings"]))


def print_summary(report, output):
    for check in report["checks"]:
        counts = Counter(item["severity"] for item in check["findings"])
        totals = ", ".join(f"{count} {level}" for level, count in sorted(counts.items()))
        print(f'{check["check"]}  {check["status"]}  {check.get("error", totals)}')
    print(f"Reports: {output}")


def write(report, output):
    atomic_write(output / "report.json", json.dumps(report, indent=2, ensure_ascii=False) + "\n")
    atomic_write(output / "report.sarif", json.dumps(sarif(report), indent=2, ensure_ascii=False) + "\n")
    atomic_write(output / "index.html", html(report))


def physical(location):
    region = {key: location[field] for field, key in
              (("line", "startLine"), ("column", "startColumn"), ("end_line", "endLine"))
              if field in location}
    result = {"artifactLocation": {"uri": quote(location["file"].replace("\\", "/"))}}
    if region:
        region.setdefault("startLine", 1)
        result["region"] = region
    return result


def sarif(report):
    runs = []
    for check in report["checks"]:
        rules = {}
        results = []
        for finding in check["findings"]:
            rule = finding["rule"]
            rules.setdefault(rule, {"id": rule})
            result = {"ruleId": rule, "level": finding["severity"],
                      "message": {"text": finding["message"]}}
            if "location" in finding:
                result["locations"] = [{"physicalLocation": physical(finding["location"])}]
            if finding.get("related"):
                result["relatedLocations"] = [
                    {"id": index, "physicalLocation": physical(location)}
                    for index, location in enumerate(finding["related"], start=1)
                ]
            results.append(result)
        invocation = {"executionSuccessful": check["status"] != "failed"}
        if "error" in check:
            invocation["toolExecutionNotifications"] = [
                {"level": "error", "message": {"text": check["error"]}}
            ]
        runs.append({"tool": {"driver": {"name": check["check"], "rules": list(rules.values())}},
                     "invocations": [invocation], "results": results})
    return {"version": "2.1.0", "$schema": "https://json.schemastore.org/sarif-2.1.0.json", "runs": runs}


def show_location(location):
    if not location:
        return ""
    suffix = [str(location[key]) for key in ("line", "column") if key in location]
    return ":".join([location["file"], *suffix])


def html(report):
    rows = []
    for check in report["checks"]:
        name = escape(check["check"])
        if check.get("error"):
            rows.append(f"<tr><td>{name}</td><td>Run failed</td><td><pre>{escape(check['error'])}</pre></td></tr>")
        for finding in check["findings"]:
            rule = escape(finding["rule"])
            severity = escape(finding["severity"])
            message = escape(finding["message"])
            locations = [finding.get("location"), *finding.get("related", [])]
            lines = "<br>".join(escape(show_location(location)) for location in locations if location)
            rows.append(f"<tr><td>{name}</td><td>{severity} · {rule}</td><td>{message}<br>{lines}</td></tr>")
    return """<!doctype html>
<html lang="en"><meta charset="utf-8"><title>Cleancheck report</title>
<style>
body {font: 16px system-ui; max-width: 80rem; margin: 2rem auto; padding: 0 1rem}
table {border-collapse: collapse; width: 100%; margin-top: 1rem}
td, th {padding: .6rem; text-align: left; vertical-align: top; border-bottom: 1px solid #ccc}
td:first-child, td:nth-child(2) {white-space: nowrap} pre {white-space: pre-wrap}
</style>
<h1>Cleancheck report</h1>
<label>Filter by check, rule, severity or file <input id="filter" type="search"></label>
<table><thead><tr><th>Check</th><th>Rule</th><th>Finding</th></tr></thead><tbody>
""" + ("\n".join(rows) or '<tr><td colspan="3">No findings</td></tr>') + """
</tbody></table>
<script>
document.querySelector('#filter').addEventListener('input', ({target}) => {
  const query = target.value.toLowerCase();
  for (const row of document.querySelectorAll('tbody tr')) {
    row.hidden = !row.textContent.toLowerCase().includes(query);
  }
});
</script></html>
"""
