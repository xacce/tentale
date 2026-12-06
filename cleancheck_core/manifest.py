import hashlib
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

import yaml

CONFIG = ".cleancheck.yml"
LOCK = ".cleancheck.lock.json"
ID = re.compile(r"[a-zA-Z0-9][a-zA-Z0-9_.-]*")
REVISION = re.compile(r"[0-9a-f]{40}|[0-9a-f]{64}")


class GitError(Exception):
    pass


def git(root, *args):
    result = subprocess.run(
        ["git", "-C", str(root), *args], capture_output=True, encoding="utf-8", errors="replace"
    )
    if result.returncode:
        raise GitError(result.stderr.strip() or f"git {args[0]} failed")
    return result.stdout


def git_root(path):
    return Path(git(path, "rev-parse", "--show-toplevel").strip())


def mapping(value, source):
    if not isinstance(value, dict) or any(not isinstance(key, str) for key in value):
        raise ValueError(f"{source} must be a mapping with string keys")
    return value


def load_yaml(path):
    try:
        return mapping(yaml.safe_load(path.read_text(encoding="utf-8")), path)
    except yaml.YAMLError as error:
        raise ValueError(f"{path}: {error}") from error


def atomic_write(path, contents):
    path.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.NamedTemporaryFile(
        dir=path.parent, mode="w", encoding="utf-8", newline="\n", delete=False
    ) as temporary:
        temporary.write(contents)
    try:
        os.replace(temporary.name, path)
    finally:
        Path(temporary.name).unlink(missing_ok=True)


def inside(root, name):
    if not isinstance(name, str) or not name or Path(name).is_absolute():
        raise ValueError(f"expected a relative path under {root}: {name!r}")
    path = (root / name).resolve()
    if not path.is_relative_to(root.resolve()):
        raise ValueError(f"path escapes {root}: {name}")
    return path


def init(root):
    path = root / CONFIG
    if not path.exists():
        with path.open("x", encoding="utf-8") as file:
            file.write("version: 1\nbundles: {}\nchecks: []\noverrides: {}\n")
    ignore = root / ".cleancheck/.gitignore"
    if not ignore.exists():
        atomic_write(ignore, "/reports/\n")


class Project:
    def __init__(self, root):
        self.root = root
        self.config = load_yaml(root / CONFIG)
        if self.config.get("version") != 1:
            raise ValueError("unsupported project config version")
        self.bundles = mapping(self.config.setdefault("bundles", {}), "bundles")
        for name, source in self.bundles.items():
            if not ID.fullmatch(name) or name == "local":
                raise ValueError(f"invalid bundle name: {name}")
            self.validate_source(mapping(source, name))
        lock_path = root / LOCK
        locked = (
            mapping(json.loads(lock_path.read_text(encoding="utf-8")), LOCK)
            if lock_path.exists() else {"version": 1, "bundles": {}}
        )
        if locked.get("version") != 1:
            raise ValueError("unsupported lock version")
        self.lock = mapping(locked.get("bundles"), "locked bundles")
        git_path = Path(git(root, "rev-parse", "--git-path", "cleancheck").strip())
        self.cache = (root / git_path).resolve()

    @staticmethod
    def validate_source(source):
        if set(source) == {"local"} and isinstance(source["local"], str):
            return
        if set(source) != {"source", "ref", "path"} or any(
            not isinstance(value, str) or not value for value in source.values()
        ):
            raise ValueError("Git bundles require source, ref and path")
        ref = source["ref"]
        if not REVISION.fullmatch(ref):
            if not ref.startswith(("refs/heads/", "refs/tags/")):
                raise ValueError("use a full Git ref, e.g. refs/tags/rust/v1.0.0, or a commit SHA")
            git(Path.cwd(), "check-ref-format", ref)

    def add(self, name, source, ref, path, local):
        if not ID.fullmatch(name) or name == "local" or name in self.bundles:
            raise ValueError(f"invalid or existing bundle name: {name}")
        if local and (ref or path != "."):
            raise ValueError("--local expects only the path to the bundle directory")
        spec = {"local": source} if local else {"source": source, "ref": ref, "path": path}
        self.validate_source(spec)
        if local:
            directory = inside(self.root, source)
            self.prepare(name, directory, self.read_bundle(name, directory), True)
        else:
            self.lock[name] = self.resolve(name, spec)
        self.bundles[name] = spec
        self.save()

    def update(self, name, ref):
        if name not in self.bundles or "local" in self.bundles[name]:
            raise ValueError(f"{name} must identify a Git bundle")
        spec = dict(self.bundles[name])
        if ref is not None:
            spec["ref"] = ref
        self.validate_source(spec)
        self.lock[name] = self.resolve(name, spec)
        self.bundles[name] = spec
        self.save()

    def save(self):
        atomic_write(self.root / CONFIG, yaml.safe_dump(self.config, sort_keys=False))
        atomic_write(self.root / LOCK, json.dumps({"version": 1, "bundles": self.lock}, indent=2) + "\n")

    def resolve(self, name, spec):
        repo, commit = self.fetch(spec["source"], spec["ref"])
        directory = inside(repo, spec["path"])
        bundle = self.read_bundle(name, directory)
        self.prepare(name, directory, bundle, True)
        return {**spec, "commit": commit, "version": bundle["version"]}

    def fetch(self, source, ref):
        source_id = hashlib.sha256(source.encode()).hexdigest()[:20]
        cache = self.cache / source_id
        cache.mkdir(parents=True, exist_ok=True)
        if REVISION.fullmatch(ref) and (cache / ref / ".git").is_dir():
            repo = cache / ref
            if git(repo, "rev-parse", "HEAD").strip() != ref or git(repo, "status", "--porcelain"):
                raise ValueError(f"modified bundle cache: {repo}")
            return repo, ref
        local_source = self.root / source
        if local_source.exists():
            source = str(local_source.resolve())
        temporary = Path(tempfile.mkdtemp(dir=cache))
        try:
            git(temporary, "init", "-q")
            git(temporary, "fetch", "-q", "--depth=1", "--", source, ref)
            commit = git(temporary, "rev-parse", "FETCH_HEAD^{commit}").strip()
            git(temporary, "checkout", "-q", "--detach", commit)
            repo = cache / commit
            try:
                temporary.rename(repo)
            except OSError:
                if not repo.is_dir():
                    raise
            return repo, commit
        finally:
            if temporary.exists():
                shutil.rmtree(temporary, onexc=_remove_readonly)

    @staticmethod
    def read_bundle(name, directory):
        bundle = load_yaml(directory / "bundle.yml")
        if bundle.get("protocol") != 1:
            raise ValueError(f"{name}: unsupported bundle protocol")
        if not re.fullmatch(r"[0-9]+\.[0-9]+\.[0-9]+(?:[-+][\w.+-]+)?", str(bundle.get("version", ""))):
            raise ValueError(f"{name}: expected a bundle version such as 1.0.0")
        return bundle

    def bundle(self, name, spec, download=False):
        if "local" in spec:
            directory = inside(self.root, spec["local"])
            bundle = self.read_bundle(name, directory)
            return directory, bundle, self.prepare(name, directory, bundle, download)
        locked = self.lock.get(name)
        if not isinstance(locked, dict) or any(locked.get(key) != value for key, value in spec.items()):
            raise ValueError(f"{name}: lock is missing or stale, run bundle-update {name}")
        commit = locked.get("commit", "")
        if not isinstance(commit, str) or not REVISION.fullmatch(commit):
            raise ValueError(f"{name}: invalid locked Git commit")
        source_id = hashlib.sha256(spec["source"].encode()).hexdigest()[:20]
        if not download and not (self.cache / source_id / commit / ".git").is_dir():
            raise ValueError(f"{name}: bundle is not installed, run bundle-sync")
        repo, actual = self.fetch(spec["source"], commit)
        directory = inside(repo, spec["path"])
        bundle = self.read_bundle(name, directory)
        if actual != commit or bundle["version"] != locked.get("version"):
            raise ValueError(f"{name}: installed bundle differs from its lock")
        return directory, bundle, self.prepare(name, directory, bundle, download)

    def prepare(self, name, directory, bundle, install):
        setup = bundle.get("setup")
        if setup is None:
            return directory
        setup = mapping(setup, f"{name}/setup")
        command = setup.get("command")
        inputs = setup.get("inputs", [])
        if not isinstance(command, list) or not command or not all(isinstance(part, str) for part in command):
            raise ValueError(f"{name}: setup needs an executable command")
        if not isinstance(inputs, list) or not all(isinstance(part, str) for part in inputs):
            raise ValueError(f"{name}: setup inputs must be a list of paths")
        digest = hashlib.sha256(json.dumps(command).encode())
        digest.update(str(directory).encode())
        for path in inputs:
            source = (directory / path).resolve()
            if not source.is_relative_to(self.root.resolve()) and not source.is_relative_to(self.cache):
                raise ValueError(f"{name}: setup input escapes the checkout")
            digest.update(hashlib.sha256(source.read_bytes()).digest())
        data = self.cache / "runtime" / digest.hexdigest()
        if data.is_dir():
            return data
        if not install:
            raise ValueError(f"{name}: bundle dependencies are missing, run bundle-sync")
        data.parent.mkdir(parents=True, exist_ok=True)
        temporary = Path(tempfile.mkdtemp(dir=data.parent))
        try:
            argv = expand(command, directory, directory, temporary)
            if Path(argv[0]).suffix.lower() in (".cmd", ".bat"):
                raise ValueError(f"{name}: use an executable or an explicit script interpreter")
            execution = subprocess.run(argv, cwd=temporary, capture_output=True, encoding="utf-8",
                                       errors="replace", timeout=600)
            if execution.returncode:
                details = execution.stderr.strip() or execution.stdout.strip()
                raise ValueError(f"{name}: setup failed ({execution.returncode}): {details[-4000:]}")
            try:
                temporary.rename(data)
            except OSError:
                if not data.is_dir():
                    raise
        finally:
            if temporary.exists():
                shutil.rmtree(temporary, onexc=_remove_readonly)
        return data

    def sync(self):
        for name, spec in self.bundles.items():
            self.bundle(name, spec, download=True)


def _remove_readonly(operation, path, error):
    if not isinstance(error, PermissionError):
        raise error
    os.chmod(path, 0o700)
    operation(path)


def expand(command, directory, bundle, data):
    variables = {"python": sys.executable, "check_dir": str(directory),
                 "bundle_dir": str(bundle), "bundle_data": str(data)}
    return [re.sub(r"\{(python|check_dir|bundle_dir|bundle_data)\}",
                   lambda match: variables[match.group(1)], part) for part in command]
