"""Exercise actual Ruff discovery when the last temporary exemption is removed."""

from __future__ import annotations

import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from tools import python_check


class PythonCheckTest(unittest.TestCase):
    def test_empty_exemptions_still_check_and_format_python(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            (root / "pyproject.toml").write_text(
                "[tool.codecheck-python]\nbound-exclusions = []\n", encoding="utf-8"
            )
            (root / "tools").mkdir()
            (root / "tools/bad.py").write_text("import os\nvalue=  1\n", encoding="utf-8")
            with patch.object(python_check, "ROOT", root):
                for command in (["ruff", "check"], ["ruff", "format", "--check"]):
                    with self.subTest(command=command):
                        self.assertNotEqual(python_check.main(command), 0)
