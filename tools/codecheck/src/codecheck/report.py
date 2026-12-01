from __future__ import annotations

import json
import os
import re
import secrets
import shlex
import xml.etree.ElementTree as ET
from collections.abc import Generator
from contextlib import contextmanager, suppress
from dataclasses import asdict, dataclass
from pathlib import Path

from codecheck.git_state import GitStateError, report_destination_is_safe, validate_report_path
from codecheck.model import RunResult, StepResult


def write_json_report(result: RunResult, path: Path | ReportDestination) -> None:
    payload = {"schema_version": 1, **asdict(result)}
    _atomic_write(path, (json.dumps(payload, indent=2) + "\n").encode())


def write_junit_report(result: RunResult, path: Path | ReportDestination) -> None:
    failures = sum(step.status in {"failed", "timed_out"} for step in result.steps)
    failures += int(bool(result.changed_paths))
    skipped = sum(step.status == "skipped" for step in result.steps)
    tests = len(result.steps) + int(bool(result.changed_paths))
    suite = ET.Element(
        "testsuite",
        {
            "name": f"codecheck.{result.pipeline}",
            "tests": str(tests),
            "failures": str(failures),
            "skipped": str(skipped),
            "time": f"{result.duration_seconds:.6f}",
            "timestamp": result.started_at,
        },
    )
    properties = ET.SubElement(suite, "properties")
    ET.SubElement(
        properties, "property", {"name": "runner_version", "value": result.runner_version}
    )
    if result.source_digest_before:
        ET.SubElement(
            properties,
            "property",
            {"name": "source_digest_before", "value": result.source_digest_before},
        )
    for step in result.steps:
        _add_step_case(suite, step)
    if result.changed_paths:
        case = ET.SubElement(suite, "testcase", {"name": "read-only guard", "classname": "policy"})
        failure = ET.SubElement(case, "failure", {"message": "verification modified repository"})
        failure.text = "\n".join(result.changed_paths)

    # ElementTree escapes markup but does not reject XML 1.0-illegal code points.
    # Sanitize the entire tree so commands, paths, attributes and output stay parseable.
    for element in suite.iter():
        element.attrib.update({key: _xml_text(value) for key, value in element.attrib.items()})
        if element.text is not None:
            element.text = _xml_text(element.text)
        if element.tail is not None:
            element.tail = _xml_text(element.tail)
    ET.indent(suite, space="  ")
    data = ET.tostring(suite, encoding="utf-8", xml_declaration=True)
    _atomic_write(path, data)


def _xml_text(value: str) -> str:
    return re.sub(r"[\x00-\x08\x0b\x0c\x0e-\x1f\ud800-\udfff\ufffe\uffff]", "\ufffd", value)


def _add_step_case(suite: ET.Element, step: StepResult) -> None:
    case = ET.SubElement(
        suite,
        "testcase",
        {
            "name": step.id,
            "classname": "codecheck.step",
            "time": f"{step.duration_seconds:.6f}",
        },
    )
    properties = ET.SubElement(case, "properties")
    ET.SubElement(properties, "property", {"name": "command", "value": shlex.join(step.command)})
    if step.status in {"failed", "timed_out"}:
        message = "command timed out" if step.status == "timed_out" else "command failed"
        failure = ET.SubElement(case, "failure", {"message": message})
        failure.text = step.output
    elif step.status == "skipped":
        ET.SubElement(case, "skipped", {"message": step.output})
    if step.output:
        output = ET.SubElement(case, "system-out")
        output.text = step.output


@dataclass(frozen=True)
class ReportDestination:
    path: Path
    directory_fd: int
    root: Path | None = None

    def verify(self) -> None:
        # Re-open without following any parent symlink and compare directory identity.
        current_fd = _open_directory(self.path.parent, create=False)
        try:
            if not os.path.samestat(os.fstat(current_fd), os.fstat(self.directory_fd)):
                raise GitStateError(f"Report directory changed: {self.path.parent}")
        finally:
            os.close(current_fd)
        if self.root is not None and not report_destination_is_safe(self.root, self.path):
            raise GitStateError(f"Report destination is no longer safe: {self.path}")


@contextmanager
def prepare_report(root: Path, path: Path) -> Generator[ReportDestination]:
    """Validate before the pipeline and retain the destination's directory handle."""
    resolved = validate_report_path(root, path)
    with _pinned_destination(resolved, root) as destination:
        yield destination


@contextmanager
def _pinned_destination(path: Path, root: Path | None = None) -> Generator[ReportDestination]:
    directory_fd = _open_directory(path.parent, create=True)
    try:
        yield ReportDestination(path, directory_fd, root)
    finally:
        os.close(directory_fd)


def _open_directory(path: Path, *, create: bool) -> int:
    """Traverse by directory descriptors; a swapped symlink is never followed."""
    descriptor = os.open(path.anchor, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
    try:
        for part in path.parts[1:]:
            if create:
                with suppress(FileExistsError):
                    os.mkdir(part, dir_fd=descriptor)
            child = os.open(part, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW, dir_fd=descriptor)
            os.close(descriptor)
            descriptor = child
        return descriptor
    except BaseException:
        os.close(descriptor)
        raise


def _atomic_write(path: Path | ReportDestination, content: bytes) -> None:
    if isinstance(path, Path):
        with _pinned_destination(path.resolve()) as destination:
            _atomic_write(destination, content)
        return
    path.verify()
    temporary = f".{path.path.name}.{secrets.token_hex(16)}"
    descriptor = os.open(
        temporary,
        os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW,
        0o600,
        dir_fd=path.directory_fd,
    )
    try:
        with os.fdopen(descriptor, "wb") as handle:
            handle.write(content)
            handle.flush()
            os.fsync(handle.fileno())
            written = os.fstat(handle.fileno())
            path.verify()
            # Both names are relative to the retained handle: replacing a leaf symlink
            # replaces that link itself, never its target. Parent swaps cannot redirect it.
            os.replace(
                temporary,
                path.path.name,
                src_dir_fd=path.directory_fd,
                dst_dir_fd=path.directory_fd,
            )
            path.verify()
            # Verify publication at the requested pathname, not only at the pinned handle.
            published = path.path.stat(follow_symlinks=False)
            if not os.path.samestat(written, published):
                raise GitStateError(f"Report file changed after publication: {path.path}")
            path.verify()
    finally:
        with suppress(FileNotFoundError):
            os.unlink(temporary, dir_fd=path.directory_fd)
