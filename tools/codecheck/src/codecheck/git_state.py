from __future__ import annotations

import hashlib
import os
import stat
import subprocess
from dataclasses import dataclass
from pathlib import Path
from typing import Literal, overload


class GitStateError(RuntimeError):
    """Raised when a read-only snapshot cannot be created."""


@dataclass(frozen=True)
class RepositoryState:
    head_identity: str
    index_digest: str
    paths: dict[str, str]

    def digest(self) -> str:
        digest = hashlib.sha256()
        digest.update(f"head\0{self.head_identity}\0".encode())
        digest.update(f"index\0{self.index_digest}\0".encode())
        for path, path_digest in sorted(self.paths.items()):
            digest.update(os.fsencode(path))
            digest.update(b"\0")
            digest.update(path_digest.encode())
            digest.update(b"\0")
        return digest.hexdigest()

    def changes_from(self, earlier: RepositoryState) -> tuple[str, ...]:
        changes: list[str] = []
        for path in sorted(earlier.paths.keys() | self.paths.keys()):
            before = earlier.paths.get(path)
            after = self.paths.get(path)
            if before is None:
                changes.append(f"added: {path}")
            elif after is None:
                changes.append(f"removed: {path}")
            elif before != after:
                changes.append(f"modified: {path}")
        if self.index_digest != earlier.index_digest:
            changes.append("modified: Git index")
        if self.head_identity != earlier.head_identity:
            changes.append("modified: Git HEAD")
        return tuple(changes)


def snapshot_repository(root: Path) -> RepositoryState:
    root = root.resolve()
    git_root = _run_git(root, "rev-parse", "--show-toplevel").stdout.strip()
    if Path(git_root).resolve() != root:
        raise GitStateError(
            f"Read-only pipelines must run from the Git root ({git_root}), not {root}"
        )

    listed = _run_git(
        root, "ls-files", "-z", "--cached", "--others", "--exclude-standard", text=False
    ).stdout
    assert isinstance(listed, bytes)
    relative_paths = [os.fsdecode(item) for item in listed.split(b"\0") if item]
    path_digests = {relative: _digest_path(root / relative) for relative in sorted(relative_paths)}

    index = _run_git(root, "ls-files", "--stage", "-z", text=False).stdout
    assert isinstance(index, bytes)
    return RepositoryState(
        head_identity=_head_identity(root),
        index_digest=hashlib.sha256(index).hexdigest(),
        paths=path_digests,
    )


def validate_report_path(root: Path, path: Path) -> Path:
    """Reject repository symlinks before resolving and validating the destination."""
    requested = path.absolute()
    if requested.is_relative_to(root):
        component = root
        for part in requested.relative_to(root).parts:
            component = component / part
            if component.is_symlink():
                raise GitStateError(f"Report path contains a symlink: {component}")
    named = Path(os.path.abspath(requested))
    resolved = named.resolve()
    if not all(report_destination_is_safe(root, candidate) for candidate in (named, resolved)):
        raise GitStateError(
            f"Report path {path} must be untracked and Git-ignored inside the repository"
        )
    return resolved


def report_destination_is_safe(root: Path, path: Path) -> bool:
    """Check an already resolved destination without resolving it again."""
    if not path.is_relative_to(root):
        return False
    relative = path.relative_to(root)
    if not relative.parts or ".git" in relative.parts:
        return False
    if _run_git(root, "ls-files", "-z", "--", str(relative)).stdout:
        return False
    result = subprocess.run(
        ["git", "-C", str(root), "check-ignore", "--no-index", "--quiet", "--", str(relative)],
        check=False,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.PIPE,
        text=True,
    )
    if result.returncode not in {0, 1}:
        raise GitStateError(f"Git could not validate report path {path}: {result.stderr.strip()}")
    return result.returncode == 0


def _head_identity(root: Path) -> str:
    symbolic = _run_git_optional(root, "symbolic-ref", "--quiet", "HEAD") or "detached"
    commit = _run_git_optional(root, "rev-parse", "--verify", "HEAD") or "unborn"
    return f"{symbolic}@{commit}"


def _run_git_optional(root: Path, *arguments: str) -> str:
    try:
        result = subprocess.run(
            ["git", "-C", str(root), *arguments],
            check=False,
            capture_output=True,
            text=True,
        )
    except OSError as error:
        raise GitStateError(f"Could not run Git: {error}") from error
    return result.stdout.strip() if result.returncode == 0 else ""


def _digest_path(path: Path) -> str:
    try:
        metadata = path.lstat()
    except FileNotFoundError:
        return "missing"

    digest = hashlib.sha256()
    if stat.S_ISLNK(metadata.st_mode):
        digest.update(b"symlink\0")
        digest.update(os.fsencode(os.readlink(path)))
    elif stat.S_ISREG(metadata.st_mode):
        executable = bool(metadata.st_mode & stat.S_IXUSR)
        digest.update(f"file:{int(executable)}\0".encode())
        with path.open("rb") as handle:
            for chunk in iter(lambda: handle.read(1024 * 1024), b""):
                digest.update(chunk)
    elif stat.S_ISDIR(metadata.st_mode):
        digest.update(b"directory\0")
        result = subprocess.run(
            ["git", "-C", str(path), "status", "--porcelain=v1", "-z"],
            check=False,
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
        )
        digest.update(result.stdout)
    else:
        digest.update(f"special:{metadata.st_mode}\0".encode())
    return digest.hexdigest()


@overload
def _run_git(
    root: Path, *arguments: str, text: Literal[True] = True
) -> subprocess.CompletedProcess[str]: ...


@overload
def _run_git(
    root: Path, *arguments: str, text: Literal[False]
) -> subprocess.CompletedProcess[bytes]: ...


def _run_git(
    root: Path, *arguments: str, text: bool = True
) -> subprocess.CompletedProcess[str] | subprocess.CompletedProcess[bytes]:
    try:
        result = subprocess.run(
            ["git", "-C", str(root), *arguments],
            check=False,
            capture_output=True,
            text=text,
        )
    except OSError as error:
        raise GitStateError(f"Could not run Git: {error}") from error
    if result.returncode != 0:
        stderr = result.stderr.strip()
        if isinstance(stderr, bytes):
            stderr = os.fsdecode(stderr)
        raise GitStateError(f"Git could not inspect {root}: {stderr}")
    return result
