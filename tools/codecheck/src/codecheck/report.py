from __future__ import annotations

import json
import os
import shlex
import tempfile
import xml.etree.ElementTree as ET
from dataclasses import asdict
from pathlib import Path

from codecheck.model import RunResult, StepResult


def write_json_report(result: RunResult, path: Path) -> None:
    payload = {"schema_version": 1, **asdict(result)}
    _atomic_write(path, (json.dumps(payload, indent=2) + "\n").encode())


def write_junit_report(result: RunResult, path: Path) -> None:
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

    ET.indent(suite, space="  ")
    data = ET.tostring(suite, encoding="utf-8", xml_declaration=True)
    _atomic_write(path, data)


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


def _atomic_write(path: Path, content: bytes) -> None:
    path = path.resolve()
    path.parent.mkdir(parents=True, exist_ok=True)
    descriptor, temporary = tempfile.mkstemp(prefix=f".{path.name}.", dir=path.parent)
    temporary_path = Path(temporary)
    try:
        with os.fdopen(descriptor, "wb") as handle:
            handle.write(content)
            handle.flush()
            os.fsync(handle.fileno())
        os.replace(temporary_path, path)
    except BaseException:
        temporary_path.unlink(missing_ok=True)
        raise
