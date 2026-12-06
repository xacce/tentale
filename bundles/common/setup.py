import shutil
import subprocess
import sys
from pathlib import Path


def main():
    source = Path(__file__).resolve().parent
    target = Path(sys.argv[1])
    for name in ("package.json", "package-lock.json"):
        shutil.copyfile(source / name, target / name)
    if sys.platform == "win32":
        npm = shutil.which("npm.cmd")
        if npm is None:
            raise SystemExit("Install Node.js with npm to use this bundle.")
        cli = Path(npm).parent / "node_modules/npm/bin/npm-cli.js"
        command = ["node", str(cli)]
    else:
        command = ["npm"]
    subprocess.run([*command, "ci", "--no-audit", "--no-fund"],
                   cwd=target, check=True)
    subprocess.run([
        "node", "-e",
        "require('@xberg-io/tree-sitter-language-pack')"
        ".packWithConfig({cacheDir:'./parsers'}).prefetch([process.argv[1]])",
        sys.argv[2],
    ], cwd=target, check=True)


if __name__ == "__main__":
    main()
