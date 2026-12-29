# SPDX-License-Identifier: GPL-3.0-only
"""Print a UTF-8 source catalog from literal translation calls in the UI."""
import ast
import json
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def messages():
    for path in sorted(ROOT.glob("*.py")):
        tree = ast.parse(path.read_text(encoding="utf-8"), str(path))
        for call in ast.walk(tree):
            if not isinstance(call, ast.Call) or not call.args:
                continue
            func = call.func
            if (isinstance(func, ast.Name) and func.id in ("tr", "mark") or
                    isinstance(func, ast.Attribute) and func.attr in ("tr", "mark")):
                value = call.args[0]
                if isinstance(value, ast.Constant) and isinstance(value.value, str):
                    yield value.value


if __name__ == "__main__":
    print(json.dumps({key: key for key in sorted(set(messages()))}, ensure_ascii=False, indent=2))
