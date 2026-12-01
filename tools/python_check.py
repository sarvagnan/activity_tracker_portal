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
        and not FIXED_EXCLUSIONS.intersection(Path(path).parts)
        and path not in exclusions
    )


def main(arguments: list[str] | None = None) -> int:
    arguments = list(sys.argv[1:] if arguments is None else arguments)
    tool = arguments.pop(0)
    with (ROOT / "pyproject.toml").open("rb") as handle:
        config = tomllib.load(handle)["tool"]
        exclusions = config["codecheck-python"]["bound-exclusions"]
    paths = eligible_python_files(ROOT, exclusions)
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
