"""Apply the single temporary bound-file exemption list to Python tools."""

from __future__ import annotations

import subprocess
import sys
import tomllib
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def main(arguments: list[str] | None = None) -> int:
    arguments = list(sys.argv[1:] if arguments is None else arguments)
    tool = arguments.pop(0)
    with (ROOT / "pyproject.toml").open("rb") as handle:
        exclusions = tomllib.load(handle)["tool"]["codecheck-python"]["bound-exclusions"]
    if tool == "ruff":
        arguments.append("--force-exclude")
        if exclusions:
            arguments.extend(["--extend-exclude", ",".join(exclusions)])
        arguments.append(".")
    elif tool == "ty":
        for path in exclusions:
            arguments.extend(["--exclude", path])
    else:
        raise ValueError(f"Unsupported Python checker: {tool}")
    return subprocess.run([tool, *arguments], cwd=ROOT, check=False).returncode


if __name__ == "__main__":
    raise SystemExit(main())
