from __future__ import annotations

import subprocess
from pathlib import Path


def make_git_repository(root: Path, *, commit: bool = False) -> Path:
    root.mkdir(parents=True, exist_ok=True)
    subprocess.run(["git", "init", "--quiet", str(root)], check=True)
    (root / ".gitignore").write_text(".results/\n", encoding="utf-8")
    (root / "source.txt").write_text("original\n", encoding="utf-8")
    subprocess.run(["git", "-C", str(root), "add", "."], check=True)
    if commit:
        subprocess.run(
            [
                "git",
                "-C",
                str(root),
                "-c",
                "user.name=Codecheck Tests",
                "-c",
                "user.email=codecheck@example.invalid",
                "commit",
                "--quiet",
                "-m",
                "initial",
            ],
            check=True,
        )
    return root
