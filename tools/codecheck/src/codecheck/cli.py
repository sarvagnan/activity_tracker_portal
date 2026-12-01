from __future__ import annotations

import argparse
import sys
from collections.abc import Sequence
from pathlib import Path

from codecheck import __version__
from codecheck.config import ConfigError, find_config, load_pipelines
from codecheck.git_state import GitStateError, report_path_is_safe
from codecheck.report import write_json_report, write_junit_report
from codecheck.runner import run_pipeline


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="codecheck",
        description="Run repository fix and verification pipelines from .codecheck.toml.",
    )
    parser.add_argument("pipeline", nargs="?", default="check", help="pipeline to run")
    parser.add_argument("--config", type=Path, help="manifest path (default: search upward)")
    parser.add_argument("--keep-going", action="store_true", help="run later steps after a failure")
    parser.add_argument("--list", action="store_true", help="list configured pipelines")
    parser.add_argument("--json-report", type=Path, help="write a JSON result report")
    parser.add_argument("--junit-report", type=Path, help="write a JUnit XML result report")
    parser.add_argument("--version", action="version", version=f"%(prog)s {__version__}")
    return parser


def main(arguments: Sequence[str] | None = None) -> int:
    parser = build_parser()
    options = parser.parse_args(arguments)
    try:
        config_path = options.config.resolve() if options.config else find_config(Path.cwd())
        pipelines = load_pipelines(config_path)
        if options.list:
            for name, pipeline in pipelines.items():
                mode = "read-only" if pipeline.read_only else "mutating"
                description = f" — {pipeline.description}" if pipeline.description else ""
                print(f"{name:16} {mode}{description}")
            return 0
        if options.pipeline not in pipelines:
            choices = ", ".join(sorted(pipelines))
            raise ConfigError(f"Unknown pipeline {options.pipeline!r}; choose one of: {choices}")

        root = config_path.parent
        json_path = _report_path(options.json_report, root) if options.json_report else None
        junit_path = _report_path(options.junit_report, root) if options.junit_report else None
        for report_path in (json_path, junit_path):
            if report_path is not None and not report_path_is_safe(root, report_path):
                raise ConfigError(
                    f"Report path {report_path} must be untracked and Git-ignored inside the repository"
                )

        result = run_pipeline(
            pipelines[options.pipeline],
            root,
            keep_going=options.keep_going,
        )
        if json_path:
            write_json_report(result, json_path)
        if junit_path:
            write_junit_report(result, junit_path)
        return 0 if result.success else 1
    except (ConfigError, GitStateError, OSError) as error:
        print(f"codecheck: {error}", file=sys.stderr)
        return 2
    except KeyboardInterrupt:
        return 130


def _report_path(path: Path, root: Path) -> Path:
    return path.absolute() if path.is_absolute() else (root / path).absolute()


if __name__ == "__main__":
    raise SystemExit(main())
