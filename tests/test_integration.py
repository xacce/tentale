import json
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

import yaml

REPO = Path(__file__).resolve().parents[1]
CORE = REPO / "cleancheck.py"
EXAMPLE = REPO / "examples/project-bundle"


class ProjectIntegration(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.base = Path(directory.name)
        self.project = self.base / "test project"
        self.project.mkdir()
        self.git(self.project, "init", "-q")
        self.run_core("init")

    def command(self, cwd, *args, exit_code=0):
        result = subprocess.run(args, cwd=cwd, capture_output=True, encoding="utf-8")
        self.assertEqual(result.returncode, exit_code, result.stdout + result.stderr)
        return result.stdout.strip()

    def git(self, cwd, *args):
        return self.command(
            cwd, "git", "-c", "user.name=Cleancheck Test", "-c", "user.email=cleancheck@example.test",
            *args,
        )

    def run_core(self, *args, exit_code=0):
        return self.command(self.project, sys.executable, str(CORE), *args, exit_code=exit_code)

    def report(self):
        return json.loads((self.project / ".cleancheck/reports/report.json").read_text(encoding="utf-8"))

    def commit(self, repo):
        self.git(repo, "add", ".")
        self.git(repo, "commit", "-qm", "Fixture")

    def test_local_bundle_and_standalone_check_share_protocol(self):
        shutil.copytree(EXAMPLE, self.project / "checks")
        self.run_core("bundle-add", "own", "checks", "--local")
        config = self.project / ".cleancheck.yml"
        current = yaml.safe_load(config.read_text(encoding="utf-8"))
        current["checks"] = ["checks/root-todo.yml"]
        config.write_text(yaml.safe_dump(current), encoding="utf-8")
        self.commit(self.project)
        (self.project / "README.md").write_text("TODO: fix later\n", encoding="utf-8")

        self.run_core("run", "--changed-from", "HEAD", exit_code=1)
        local, own = self.report()["checks"]
        self.assertEqual([item["check"] for item in (local, own)], ["local/root-todo", "own/root-todo"])
        self.assertEqual(local["findings"], own["findings"])
        self.assertEqual(local["findings"][0]["location"]["file"], "README.md")
        self.assertTrue((self.project / ".cleancheck/reports/index.html").is_file())
        sarif = self.project / ".cleancheck/reports/report.sarif"
        result = json.loads(sarif.read_text(encoding="utf-8"))["runs"][0]["results"][0]
        self.assertEqual(result["ruleId"], "root-todo")

    def test_git_bundle_pin_sync_update_and_failure(self):
        bundle = self.base / "other repo"
        shutil.copytree(EXAMPLE, bundle)
        self.git(bundle, "init", "-q")
        self.commit(bundle)
        self.git(bundle, "tag", "v1.0.0")
        self.run_core("bundle-add", "external", str(bundle), "--ref", "refs/tags/v1.0.0")
        self.commit(self.project)
        initial = self.git(bundle, "rev-parse", "HEAD")

        manifest = bundle / "bundle.yml"
        manifest.write_text(manifest.read_text().replace("1.0.0", "1.1.0"), encoding="utf-8")
        (bundle / "check.py").write_text('raise SystemExit("fixture failure")\n', encoding="utf-8")
        self.commit(bundle)
        self.git(bundle, "tag", "v1.1.0")

        clone = self.base / "fresh clone"
        self.git(self.base, "clone", "-q", str(self.project), str(clone))
        self.project = clone
        self.run_core("run", exit_code=2)
        self.run_core("bundle-sync")
        self.assertIn(initial, self.run_core("bundle-list"))
        self.run_core("run")
        self.run_core("bundle-update", "external", "--ref", "refs/tags/v1.1.0")
        self.assertIn("1.1.0", self.run_core("bundle-list"))
        (clone / "README.md").write_text("TODO: fix later\n", encoding="utf-8")
        self.run_core("run", exit_code=2)
        self.assertIn("fixture failure", self.report()["checks"][0]["error"])


if __name__ == "__main__":
    unittest.main()
