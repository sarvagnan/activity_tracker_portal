"""Apply the single temporary bound-file exemption list to Python tools."""

from __future__ import annotations

import os
import subprocess
import sys
import tomllib
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
FIXED_EXCLUSIONS = {".venv", "node_modules", "sender", ".vouch", "vouch.lock", ".codecheck-results"}


def eligible_python_files(root: Path, exclusions: list[str]) -> list[str]:
    """Include tracked files even when an ignore pattern matches their names."""
    result = subprocess.run(
        ["git", "-C", str(root), "ls-files", "-z", "--cached", "--others", "--exclude-standard"],
        check=True,
        stdout=subprocess.PIPE,
    )
    paths = {os.fsdecode(path) for path in result.stdout.split(b"\0") if path}
    return sorted(
        path
        for path in paths
        if path.endswith(".py")
        and not any(path == fixed or path.startswith(fixed + "/") for fixed in FIXED_EXCLUSIONS)
        and path not in exclusions
    )


def checker_python_files(root: Path, exclusions: list[str], *, mutating: bool) -> list[str]:
    """Resolve targets before invoking a checker; never mutate through an alias."""
    inventory = set(eligible_python_files(root, exclusions))
    paths = set()
    for name in sorted(inventory):
        candidate = root / name
        if mutating and candidate.is_symlink():
            raise ValueError(f"Refusing to fix symlinked Python path: {name!r}")
        try:
            target = candidate.resolve()
        except RuntimeError as error:
            raise ValueError(f"Cannot resolve Python target: {name!r}") from error
        if mutating and target != candidate:
            raise ValueError(f"Refusing to fix symlinked Python path: {name!r}")
        relative = target.relative_to(root).as_posix() if target.is_relative_to(root) else None
        if relative not in inventory or not target.is_file():
            print(f"Excluding ineligible Python target: {name!r}", file=sys.stderr)
            continue
        if mutating and target.stat().st_nlink > 1:
            raise ValueError(f"Refusing to fix hard-linked Python path: {name!r}")
        paths.add(relative)
    return sorted(paths)


def validate_tool_environment() -> None:
    """Refuse inherited tool settings, including redirected diagnostic output."""
    for tool in ("ruff", "ty"):
        overrides = sorted(name for name in os.environ if name.startswith(tool.upper() + "_"))
        if overrides:
            raise ValueError(f"Competing {tool} environment overrides: {', '.join(overrides)}")


def validate_ty_sources(root: Path) -> None:
    """Discovery may use only the root pyproject policy validated below."""
    user_directories = {
        Path.home() / ".config/ty",
        Path.home() / "Library/Application Support/ty",
    }
    for variable in ("XDG_CONFIG_HOME", "APPDATA"):
        if value := os.environ.get(variable):
            user_directories.add(Path(value) / "ty")
    for directory in user_directories:
        for name in ("ty.toml", ".ty.toml"):
            if (directory / name).exists():
                raise ValueError(f"Competing user-level ty configuration: {directory / name}")
    for directory, children, files in os.walk(root):
        children[:] = [
            name
            for name in children
            if (Path(directory) / name).relative_to(root).as_posix()
            not in FIXED_EXCLUSIONS | {".git"}
        ]
        for name in ("ty.toml", ".ty.toml"):
            if name in files:
                raise ValueError(f"Competing ty configuration: {Path(directory) / name}")


def main(arguments: list[str] | None = None) -> int:
    arguments = list(sys.argv[1:] if arguments is None else arguments)
    tool = arguments.pop(0)
    probe_file = None
    if arguments[:1] == ["--codecheck-file"]:
        _, probe_file = arguments[:2]
        del arguments[:2]
    with (ROOT / "pyproject.toml").open("rb") as handle:
        config = tomllib.load(handle)["tool"]
        exclusions = config["codecheck-python"]["bound-exclusions"]
    mutating = tool == "ruff" and (
        "--fix" in arguments or (arguments[0] == "format" and "--check" not in arguments)
    )
    try:
        validate_tool_environment()
        paths = checker_python_files(ROOT, exclusions, mutating=mutating)
        if tool == "ty":
            validate_ty_sources(ROOT)
        if probe_file is not None:
            if mutating or probe_file not in paths:
                raise ValueError(f"Invalid read-only coverage probe: {probe_file!r}")
            paths = [probe_file]
    except (OSError, ValueError) as error:
        print(str(error), file=sys.stderr)
        return 2
    if tool == "ruff":
        # Pin the root policy: directory-local Ruff configs cannot narrow the gate.
        arguments.extend(
            [
                "--config",
                str(ROOT / "pyproject.toml"),
                "--no-force-exclude",
                "--no-respect-gitignore",
            ]
        )
        if arguments[0] == "check":
            # Project `fix` or `fix-only` settings must not turn a read-only
            # check into a rewrite, or let a fix run hide remaining violations.
            arguments.extend(["--no-fix-only"] if mutating else ["--no-fix", "--no-fix-only"])
    elif tool == "ty":
        ty_config = config.get("ty", {})
        policies = [ty_config, *ty_config.get("overrides", [])]
        for policy in policies:
            if any(level != "error" for level in policy.get("rules", {}).values()):
                print(
                    "ty rule overrides must retain default rules or use error severity",
                    file=sys.stderr,
                )
                return 2
        arguments.extend(
            ["--project", str(ROOT), "--no-force-exclude", "--no-respect-ignore-files"]
        )
    else:
        raise ValueError(f"Unsupported Python checker: {tool}")
    # With no positional paths either checker defaults to directory discovery.
    if not paths:
        return 0
    return subprocess.run([tool, *arguments, "--", *paths], cwd=ROOT, check=False).returncode


if __name__ == "__main__":
    raise SystemExit(main())
