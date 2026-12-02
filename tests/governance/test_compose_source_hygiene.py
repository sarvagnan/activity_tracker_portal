"""Source hygiene for the four compose-range modules.

Each compose module may import only the package root, its declared dependencies, and itself; it may not import a
private module or name from the package, use any dynamic import or code execution, or read a private name of a
package module. The Operator moved this enforcement out of the bound acceptance packs and into this unbound
governance test plus implementation review on 2026-12-02 (docs/governance/delivery-flow.md, Gate B blocking
standard). It reads static source only: no scope or flow is modelled and nothing is imported or executed, so a
false positive is possible and is corrected here, in review, rather than in a bound pack.
"""

from __future__ import annotations

import ast
import json
import unittest
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parents[2]
PACKAGE = "activity_tracker_portal"
UNITS = ("steps", "heart_rate", "sleep", "weight")
# No dynamic import or code execution, in any spelling.
FORBIDDEN_NAMES = frozenset({"__import__", "importlib", "exec", "eval", "compile"})
REFLECTION = frozenset({"getattr", "hasattr", "setattr", "delattr"})


def is_private(name: str) -> bool:
    return name.startswith("_") and not (name.startswith("__") and name.endswith("__"))


def own_module(unit: str) -> str:
    return f"compose_{unit}_range"


def allowed_modules(unit: str) -> frozenset[str]:
    """The unit's declared dependencies, from its scope contract, and the unit's own module."""
    contract_path = (
        PROJECT_ROOT / f"governance/scopes/compose-{unit.replace('_', '-')}-range.1.json"
    )
    contract = json.loads(contract_path.read_text(encoding="utf-8"))
    declared = {item["scope"].replace("-", "_") for item in contract["dependencies"]}
    return frozenset(declared | {own_module(unit)})


def violations(source: str, own: str, allowed: frozenset[str]) -> list[str]:
    """Every hygiene violation in one compose module's source."""
    tree = ast.parse(source)
    found: list[str] = []
    # Names bound anywhere in the file by an import of a package module other than the unit's own, or of the
    # package root itself. Any binding counts; scope is not modelled.
    package_names: set[str] = set()
    # Names bound to a reflection builtin through `from builtins import getattr as g`, and the builtins themselves.
    reflection_names: dict[str, str] = {name: name for name in REFLECTION | {"vars"}}
    # `builtins` itself and every `import builtins as b` alias.
    builtins_names = {"builtins"} | {
        alias.asname
        for node in ast.walk(tree)
        if isinstance(node, ast.Import)
        for alias in node.names
        if alias.name == "builtins" and alias.asname
    }

    def check_module(dotted: str) -> None:
        """A package module named by an import: the root, an allowed module, or the unit's own."""
        parts = dotted.split(".")
        # The package root, and its standard metadata such as `__name__`, are not modules.
        if len(parts) == 1 or (parts[1].startswith("__") and parts[1].endswith("__")):
            return
        if any(is_private(part) for part in parts[1:]):
            found.append(f"private package module {dotted}")
        elif parts[1] not in allowed:
            found.append(f"undeclared package module {dotted}")

    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            for alias in node.names:
                top = alias.name.split(".")[0]
                if top == "importlib":
                    found.append(f"import {alias.name}")
                elif top == PACKAGE:
                    check_module(alias.name)
                    parts = alias.name.split(".")
                    if alias.asname is None:
                        package_names.add(PACKAGE)
                    elif len(parts) == 1 or parts[1] != own:
                        package_names.add(alias.asname)
        elif isinstance(node, ast.ImportFrom):
            if node.level > 1:
                found.append("relative import beyond the package")
                continue
            module = node.module or ""
            # A relative import always resolves against the package itself.
            base = (PACKAGE + ("." + module if module else "")) if node.level == 1 else module
            top = base.split(".")[0]
            if top == "importlib":
                found.append(f"from {base} import")
                continue
            if base == "builtins":
                for alias in node.names:
                    if alias.name in FORBIDDEN_NAMES:
                        found.append(f"from builtins import {alias.name}")
                    elif alias.name in reflection_names:
                        reflection_names[alias.asname or alias.name] = alias.name
                continue
            if top != PACKAGE:
                continue
            check_module(base)
            for alias in node.names:
                if alias.name == "*":
                    found.append(f"star import from {base}")
                elif base == PACKAGE:
                    check_module(f"{PACKAGE}.{alias.name}")
                    if alias.name != own:
                        package_names.add(alias.asname or alias.name)
                elif is_private(alias.name) and base.split(".")[1] != own:
                    found.append(f"private name {alias.name} from {base}")
        elif isinstance(node, ast.Name) and node.id in FORBIDDEN_NAMES:
            found.append(f"use of {node.id}")
        elif isinstance(node, ast.Attribute) and (
            node.attr == "__import__"
            or (
                isinstance(node.value, ast.Name)
                and node.value.id in builtins_names
                and node.attr in FORBIDDEN_NAMES
            )
        ):
            found.append(f"use of {node.attr}")

    def package_module(expr: ast.expr) -> bool:
        """A name bound by a package import, or the fully qualified `activity_tracker_portal.<module>`."""
        if isinstance(expr, ast.Name):
            return expr.id in package_names
        return (
            isinstance(expr, ast.Attribute)
            and isinstance(expr.value, ast.Name)
            and expr.value.id == PACKAGE
            and PACKAGE in package_names
            and expr.attr != own
        )

    # A simple assignment from such a name, or from the fully qualified chain, binds another such name.
    assignments = [
        node
        for node in ast.walk(tree)
        if isinstance(node, ast.Assign)
        and len(node.targets) == 1
        and isinstance(node.targets[0], ast.Name)
    ]

    def reflection(function: ast.expr) -> str | None:
        """The reflection builtin a call target names: `getattr`, an alias of it, or `builtins.getattr`."""
        if isinstance(function, ast.Name):
            return reflection_names.get(function.id)
        if (
            isinstance(function, ast.Attribute)
            and isinstance(function.value, ast.Name)
            and function.value.id in builtins_names
            and function.attr in REFLECTION | {"vars"}
        ):
            return function.attr
        return None

    grown = True
    while grown:
        grown = False
        for node in assignments:
            target = node.targets[0]
            if (
                isinstance(target, ast.Name)
                and target.id not in package_names
                and package_module(node.value)
            ):
                package_names.add(target.id)
                grown = True
            # `g = getattr` or `v = builtins.vars` binds another reflection name.
            named = reflection(node.value)
            if (
                isinstance(target, ast.Name)
                and named is not None
                and reflection_names.get(target.id) != named
            ):
                reflection_names[target.id] = named
                grown = True

    def private_literal(expr: ast.expr) -> bool:
        return (
            isinstance(expr, ast.Constant)
            and isinstance(expr.value, str)
            and is_private(expr.value)
        )

    for node in ast.walk(tree):
        if isinstance(node, ast.Attribute) and package_module(node.value):
            if is_private(node.attr):
                found.append(f"private attribute {node.attr}")
            elif (
                isinstance(node.value, ast.Name)
                and node.value.id == PACKAGE
                and not node.attr.startswith("__")
                and node.attr not in allowed
            ):
                found.append(f"undeclared package module {PACKAGE}.{node.attr}")
        elif isinstance(node, ast.Call):
            arguments = node.args
            name = reflection(node.func)
            if (
                name in REFLECTION
                and len(arguments) >= 2
                and package_module(arguments[0])
                and private_literal(arguments[1])
            ):
                found.append(f"{name} of a private name")
        if isinstance(node, ast.Subscript) and private_literal(node.slice):
            target = node.value
            if (
                isinstance(target, ast.Call)
                and reflection(target.func) == "vars"
                and target.args
                and package_module(target.args[0])
            ) or (
                isinstance(target, ast.Attribute)
                and target.attr == "__dict__"
                and package_module(target.value)
            ):
                found.append("namespace read of a private name")
        if (
            isinstance(node, ast.Call)
            and isinstance(node.func, ast.Attribute)
            and node.func.attr in ("get", "pop", "setdefault", "__getitem__")
            and node.args
            and private_literal(node.args[0])
        ):
            target = node.func.value
            if (
                isinstance(target, ast.Call)
                and reflection(target.func) == "vars"
                and target.args
                and package_module(target.args[0])
            ) or (
                isinstance(target, ast.Attribute)
                and target.attr == "__dict__"
                and package_module(target.value)
            ):
                found.append("namespace read of a private name")
    return found


WEIGHT_OWN = own_module("weight")
WEIGHT_ALLOWED = frozenset(
    {"range_summary_contract", "derive_weight_series", "summary_contract", WEIGHT_OWN}
)

# Each must be refused, as if in compose_weight_range.py.
REFUSED = (
    "from . import interpret_steps",
    "import activity_tracker_portal.interpret_steps",
    "from activity_tracker_portal.duplicate_observation_contract import resolve",
    "from . import _interpret_projection_json",
    "from ._interpret_projection_json import canonical_bytes",
    "import activity_tracker_portal._interpret_projection_json",
    "from .summary_contract import _encode",
    "from activity_tracker_portal.summary_contract import _load_object as load",
    "from .. import anything",
    "from . import *",
    "from .summary_contract import *",
    "from . import summary_contract\nsummary_contract._encode({})",
    "from . import summary_contract as sc\nsc._encode({})",
    "import activity_tracker_portal.summary_contract as sc\nsc._digest",
    "import activity_tracker_portal.summary_contract\nactivity_tracker_portal.summary_contract._encode",
    "import activity_tracker_portal\nactivity_tracker_portal.interpret_steps.PROCESSOR",
    "from . import derive_weight_series\ngetattr(derive_weight_series, '_require')",
    "from . import summary_contract\nhasattr(summary_contract, '_encode')",
    "from builtins import getattr as _get\nfrom . import summary_contract\n_get(summary_contract, '_require')",
    "import builtins\nfrom . import summary_contract\nbuiltins.getattr(summary_contract, '_digest')",
    "from builtins import vars as v\nfrom . import summary_contract\nv(summary_contract)['_encode']",
    "from . import summary_contract\nvars(summary_contract)['_encode']",
    "from . import summary_contract\nvars(summary_contract).get('_encode')",
    "from . import summary_contract\nsummary_contract.__dict__['_encode']",
    "from . import summary_contract\n_shared = summary_contract\n_lookup = _shared._encode",
    "import activity_tracker_portal.summary_contract\nsc = activity_tracker_portal.summary_contract\nsc._digest",
    "__import__('activity_tracker_portal', fromlist=('interpret_steps',))",
    "__import__('', {'__package__': 'activity_tracker_portal.summary_contract'}, None, ('interpret_steps',), 2)",
    "imp = __import__",
    "import builtins\nbuiltins.__import__('json')",
    "from builtins import __import__ as load",
    "import importlib\nimportlib.import_module('activity_tracker_portal.interpret_steps')",
    "from importlib import import_module",
    "import importlib.util",
    "exec('x = 1')",
    "eval('1')",
    "compile('1', 'x', 'eval')",
    "from . import summary_contract\nv = vars\nv(summary_contract)['_encode']",
    "from . import summary_contract\ng = getattr\ng(summary_contract, '_digest')",
    "import builtins\nfrom . import summary_contract\nh = builtins.hasattr\nh(summary_contract, '_digest')",
    "import builtins as _b\nfrom . import summary_contract\n_b.vars(summary_contract)['_encode']",
    "import builtins as _b\n_b.eval('1')",
    "import builtins\nbuiltins.exec('x = 1')",
    "import builtins\nbuiltins.eval('1')",
    "import builtins\nbuiltins.compile('1', 'x', 'eval')",
)
# Idiomatic conforming code must be permitted.
PERMITTED = (
    "import re\nPATTERN = re.compile('[0-9]+')",
    "from __future__ import annotations\nimport hashlib\nfrom collections.abc import Iterable, Mapping\n"
    "from dataclasses import dataclass\nfrom datetime import date, datetime, timezone",
    "from . import derive_weight_series, range_summary_contract, summary_contract",
    "from .range_summary_contract import RangeDay, RangePeriod, RangeSummary, RangeSummaryFailure",
    "from activity_tracker_portal.summary_contract import HealthSummary as _HealthSummary",
    "from . import derive_weight_series as _series\n_series.decode_weight_series_body",
    "import activity_tracker_portal.summary_contract as sc\nsc.PUBLICATION_CONDITIONS",
    "import activity_tracker_portal\nactivity_tracker_portal.__name__\nactivity_tracker_portal.summary_contract.MEASURES",
    "from . import summary_contract\nsummary_contract.__name__\nsummary_contract.HealthSummary",
    "from activity_tracker_portal import __name__ as _portal_name",
    "import activity_tracker_portal as _portal\n_portal.__name__",
    "from .compose_weight_range import _Refusal",
    "from . import compose_weight_range as me\nme._Refusal",
    "class _Refusal(Exception):\n    pass\ndef _require(condition):\n    if not condition:\n"
    "        raise _Refusal('weight-range-input-invalid')",
    "def _check(day):\n    return type(day)._field_names if hasattr(day, '_x') else getattr(day, '_y', None)",
    "import hashlib\n_digest = hashlib.sha256\ndef f(body):\n    return _digest(body).hexdigest()",
    "from . import summary_contract as state\nclass _Refusal(Exception):\n    _index = 0\n"
    "def f():\n    try:\n        pass\n    except _Refusal as e:\n        return e._index\n    return state.HealthSummary",
    "def _number(text):\n    return int(text)\nclass _Decimal:\n    def _read(self, text):\n"
    "        return _number(text)\nreader = _Decimal()\nreader._read('1')",
)


class ComposeSourceHygieneTest(unittest.TestCase):
    def test_allowed_modules_come_from_the_scope_contracts(self) -> None:
        self.assertEqual(allowed_modules("weight"), WEIGHT_ALLOWED)
        for unit in UNITS:
            with self.subTest(unit=unit):
                self.assertIn("range_summary_contract", allowed_modules(unit))
                self.assertIn(own_module(unit), allowed_modules(unit))

    def test_compose_modules_are_clean(self) -> None:
        for unit in UNITS:
            with self.subTest(unit=unit):
                path = PROJECT_ROOT / f"src/{PACKAGE}/{own_module(unit)}.py"
                source = path.read_text(encoding="utf-8")
                self.assertEqual(violations(source, own_module(unit), allowed_modules(unit)), [])

    def test_refused_forms_are_refused(self) -> None:
        for source in REFUSED:
            with self.subTest(source=source):
                self.assertNotEqual(violations(source, WEIGHT_OWN, WEIGHT_ALLOWED), [])

    def test_conforming_forms_are_permitted(self) -> None:
        for source in PERMITTED:
            with self.subTest(source=source):
                self.assertEqual(violations(source, WEIGHT_OWN, WEIGHT_ALLOWED), [])


if __name__ == "__main__":
    unittest.main()
