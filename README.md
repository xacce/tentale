# Tentale

Tentale runs project checks and combines their results in one report. Add the core as a Git submodule, then choose which bundles to install. Every bundle uses the same manifest and check protocol, whether it comes from this repository or from your project.

## Add Tentale to a project

You need Git and Python 3.13+. The Rust, C#, and GPU Slang bundles also need Node.js 22+ and npm. This is a private repository, so Git needs credentials with read access. Run these commands from the root of your project's Git repository.

```sh
git submodule add https://github.com/xacce/tentale.git tools/cleancheck
git -C tools/cleancheck checkout core/v1.0.0
python -m pip install -r tools/cleancheck/requirements.txt
python tools/cleancheck/cleancheck.py init
python tools/cleancheck/cleancheck.py bundle-add rust https://github.com/xacce/tentale.git --path bundles/rust --ref refs/tags/rust/v1.0.0
python tools/cleancheck/cleancheck.py run
```

To install C# or GPU Slang, use the same `bundle-add` command with `csharp` or `slang` in place of each `rust` in that command. Commit `.gitmodules`, the submodule entry, `.cleancheck.yml`, `.cleancheck.lock.json`, and `.cleancheck/.gitignore`.

## Run from a fresh clone or CI

```sh
git submodule update --init
python -m pip install -r tools/cleancheck/requirements.txt
python tools/cleancheck/cleancheck.py bundle-sync
python tools/cleancheck/cleancheck.py run
```

Use `run --changed-from HEAD` to restrict file-scoped checks to changes since `HEAD`, including untracked files. Project-scoped checks still receive all matching files so they can find duplicates and relationships across files.

## Write your own checks and bundles

Put the checker program and its YAML manifest in your project. To try it, copy the example bundle to `checks/own` and install it with the command below. You can also publish the same directory as a Git repository, tag it, and install it with `bundle-add own URL --ref refs/tags/v1.0.0`. [Example bundle](examples/project-bundle)

```sh
python tools/cleancheck/cleancheck.py bundle-add own checks/own --local
```

For a standalone check, add its manifest path under `checks` in `.cleancheck.yml`.

```yaml
checks:
  - checks/own/root-todo.yml
overrides:
  local/root-todo:
    settings:
      allowed_directory: docs/notes/
```

The manifest declares the command, scope, and settings. The checker reads one JSON request from stdin and writes one JSON response to stdout. [Protocol and manifest reference](PROTOCOL.md)

## Checks and reports

The Rust, C#, and Slang bundles use syntax trees to find duplicate blocks and measure cyclomatic complexity. Duplicate detection ignores whitespace and comments, preserves differences in names and literals, and finds exact structural matches across files of the same language. The report lists complexity and duplicates as separate findings.

The bundles also include optional Clippy, `dotnet build`, and `slangc` checks. Install the corresponding compiler or SDK and enable the check under `overrides`. Use `settings.args` for project-specific arguments such as a custom manifest, a solution file, or a shader entry point.

```yaml
overrides:
  rust/clippy:
    enabled: true
    settings:
      args: ["--workspace", "--locked"]
  slang/slangc:
    enabled: true
    settings:
      args: ["shaders/main.slang", "-entry", "main", "-target", "spirv", "-o", "{output}"]
  slang/quality:
    settings:
      max_complexity: 8
      rules:
        - id: test-location
          name_pattern: "^test_"
          allowed_path_pattern: "(^tests/|_test[.]slang$)"
          message: "Move this test function into a shader test file."
```

Open `.cleancheck/reports/index.html` for the filterable report. JSON and SARIF reports are in the same directory. The run command exits with 0 on success, 1 when findings meet the severity threshold, and 2 when a checker or the configuration fails. Warnings fail CI by default. Use `--fail-on error` to fail on errors only.

## Update the core and bundles

- To update the core, fetch a new core tag in the submodule, check it out, and commit the new submodule pointer in your project.
- To update a bundle, run `python tools/cleancheck/cleancheck.py bundle-update rust --ref refs/tags/rust/v1.0.0` with the desired tag. For a bundle configured to follow a branch, omit `--ref` to update to the branch's current commit.
- `bundle-sync` restores the commits recorded in the lockfile. Package versions are pinned in the bundle's own commit. Your project controls the versions of Clippy, the .NET SDK, and Slang supplied through PATH.
- Bundles can run setup commands during installation. Install bundles from sources you trust to run code on your machine.

To test the core, run `python -m unittest discover -s tests -v` from the Tentale repository.
