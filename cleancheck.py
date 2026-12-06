import argparse
import subprocess
import sys
from pathlib import Path

from cleancheck_core import manifest, report, runner


def main():
    parser = argparse.ArgumentParser(description="Run project-owned checks and Git bundles.")
    parser.add_argument("--root", type=Path, default=Path.cwd())
    commands = parser.add_subparsers(dest="action", required=True)
    commands.add_parser("init")
    add = commands.add_parser("bundle-add")
    add.add_argument("name")
    add.add_argument("source", help="Git URL, or a project-relative directory with --local")
    add.add_argument("--path", default=".", help="bundle directory within a Git repository")
    add.add_argument("--ref", help="Git tag or branch")
    add.add_argument("--local", action="store_true")
    update = commands.add_parser("bundle-update")
    update.add_argument("name")
    update.add_argument("--ref")
    commands.add_parser("bundle-sync")
    commands.add_parser("bundle-list")
    run = commands.add_parser("run")
    run.add_argument("--changed-from", metavar="GIT_REV")
    run.add_argument("--output", type=Path, default=Path(".cleancheck/reports"))
    run.add_argument("--fail-on", choices=("error", "warning", "note"), default="warning")
    args = parser.parse_args()
    try:
        root = manifest.git_root(args.root)
        if args.action == "init":
            manifest.init(root)
            return 0
        project = manifest.Project(root)
        match args.action:
            case "bundle-add":
                project.add(args.name, args.source, args.ref, args.path, args.local)
            case "bundle-update":
                project.update(args.name, args.ref)
            case "bundle-sync":
                project.sync()
            case "bundle-list":
                for name, source in project.bundles.items():
                    lock = project.lock.get(name, {})
                    print(name, lock.get("version", ""), lock.get("commit", source.get("local", "unlocked")))
            case "run":
                result = runner.run(project, args.changed_from)
                output = root / args.output
                report.write(result, output)
                report.print_summary(result, output)
                return report.exit_code(result, args.fail_on)
        return 0
    except (OSError, ValueError, manifest.GitError, subprocess.TimeoutExpired) as error:
        print(f"cleancheck: {error}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    sys.exit(main())
