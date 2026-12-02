from __future__ import annotations

import tempfile
import unittest
from pathlib import Path

from codecheck.config import ConfigError, find_config, load_pipelines


def _write(path: Path, content: str) -> Path:
    path.write_text(content, encoding="utf-8")
    return path


class CodecheckTests(unittest.TestCase):
    def setUp(self) -> None:
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.tmp_path = Path(temporary.name).resolve()

    def test_loads_and_expands_includes_in_order(self) -> None:
        tmp_path = self.tmp_path
        config = _write(
            tmp_path / ".codecheck.toml",
            """
    version = 1
    [pipelines.base]
    read_only = true
    [[pipelines.base.steps]]
    id = "first"
    command = ["tool", "one"]
    [pipelines.all]
    read_only = true
    includes = ["base"]
    [[pipelines.all.steps]]
    id = "second"
    command = ["tool", "two"]
    timeout_seconds = 2
    [pipelines.all.steps.environment]
    MODE = "test"
    """,
        )

        pipelines = load_pipelines(config)

        assert [step.id for step in pipelines["all"].steps] == ["first", "second"]
        assert pipelines["all"].steps[1].timeout_seconds == 2.0
        assert pipelines["all"].steps[1].environment == {"MODE": "test"}

    def test_find_config_searches_parent_directories(self) -> None:
        tmp_path = self.tmp_path
        config = _write(
            tmp_path / ".codecheck.toml", "version = 1\n[pipelines.x]\nread_only = true\n"
        )
        nested = tmp_path / "a" / "b"
        nested.mkdir(parents=True)

        assert find_config(nested) == config

    def test_rejects_include_cycle(self) -> None:
        tmp_path = self.tmp_path
        config = _write(
            tmp_path / ".codecheck.toml",
            """
    version = 1
    [pipelines.a]
    read_only = true
    includes = ["b"]
    [pipelines.b]
    read_only = true
    includes = ["a"]
    """,
        )

        with self.assertRaisesRegex(ConfigError, "include cycle"):
            load_pipelines(config)

    def test_rejects_mutating_include_in_read_only_pipeline(self) -> None:
        tmp_path = self.tmp_path
        config = _write(
            tmp_path / ".codecheck.toml",
            """
    version = 1
    [pipelines.fix]
    read_only = false
    [[pipelines.fix.steps]]
    id = "format"
    command = ["formatter"]
    [pipelines.check]
    read_only = true
    includes = ["fix"]
    """,
        )

        with self.assertRaisesRegex(ConfigError, "cannot include mutating"):
            load_pipelines(config)

    def test_rejects_duplicate_expanded_step_ids(self) -> None:
        tmp_path = self.tmp_path
        config = _write(
            tmp_path / ".codecheck.toml",
            """
    version = 1
    [pipelines.base]
    read_only = true
    [[pipelines.base.steps]]
    id = "same"
    command = ["one"]
    [pipelines.all]
    read_only = true
    includes = ["base"]
    [[pipelines.all.steps]]
    id = "same"
    command = ["two"]
    """,
        )

        with self.assertRaisesRegex(ConfigError, "duplicate step IDs"):
            load_pipelines(config)

    def test_rejects_invalid_timeout_zero(self) -> None:
        timeout = "0"
        tmp_path = self.tmp_path
        config = _write(
            tmp_path / ".codecheck.toml",
            f"""
    version = 1
    [pipelines.check]
    read_only = true
    [[pipelines.check.steps]]
    id = "x"
    command = ["x"]
    timeout_seconds = {timeout}
    """,
        )

        with self.assertRaisesRegex(ConfigError, "positive number"):
            load_pipelines(config)

    def test_rejects_invalid_timeout_negative(self) -> None:
        timeout = "-1"
        tmp_path = self.tmp_path
        config = _write(
            tmp_path / ".codecheck.toml",
            f"""
    version = 1
    [pipelines.check]
    read_only = true
    [[pipelines.check.steps]]
    id = "x"
    command = ["x"]
    timeout_seconds = {timeout}
    """,
        )

        with self.assertRaisesRegex(ConfigError, "positive number"):
            load_pipelines(config)

    def test_rejects_invalid_timeout_boolean(self) -> None:
        timeout = "true"
        tmp_path = self.tmp_path
        config = _write(
            tmp_path / ".codecheck.toml",
            f"""
    version = 1
    [pipelines.check]
    read_only = true
    [[pipelines.check.steps]]
    id = "x"
    command = ["x"]
    timeout_seconds = {timeout}
    """,
        )

        with self.assertRaisesRegex(ConfigError, "positive number"):
            load_pipelines(config)

    def test_rejects_cwd_outside_repository(self) -> None:
        tmp_path = self.tmp_path
        config = _write(
            tmp_path / ".codecheck.toml",
            """
    version = 1
    [pipelines.check]
    read_only = true
    [[pipelines.check.steps]]
    id = "x"
    command = ["x"]
    cwd = ".."
    """,
        )

        with self.assertRaisesRegex(ConfigError, "stay inside"):
            load_pipelines(config)
