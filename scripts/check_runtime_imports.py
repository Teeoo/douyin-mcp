# -*- coding: utf-8 -*-
"""Assert that every module the package imports is actually installed.

The image lists its runtime packages by hand, which is what layer caching wants
and also where one can quietly go missing: the failure then surfaces as a
``ModuleNotFoundError`` when the server starts rather than when the image is
built. Run this after installing the dependencies and before starting anything.

    python scripts/check_runtime_imports.py
"""
from __future__ import annotations

import re
import sys
from importlib import import_module
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SOURCE = ROOT / "src" / "douyin_mcp"

#: ``from .im import x`` and ``from .douyin_sign.sign import y`` start with a dot, so
#: requiring an alphanumeric first character keeps relative imports out.
IMPORT_LINE = re.compile(r"^\s*(?:import|from)\s+([A-Za-z0-9_][A-Za-z0-9_.]*)",
                         re.MULTILINE)


def collected(source: Path = SOURCE) -> set[str]:
    """Top-level modules ``source`` imports, minus the standard library."""
    names: set[str] = set()
    for path in sorted(source.rglob("*.py")):
        for match in IMPORT_LINE.finditer(path.read_text(encoding="utf-8")):
            root = match.group(1).split(".")[0]
            if not root or root.startswith("."):
                continue
            if root not in sys.stdlib_module_names and root != "douyin_mcp":
                names.add(root)
    return names


def main(source: Path = SOURCE) -> int:
    names = collected(source)
    missing: list[tuple[str, str]] = []
    for name in sorted(names):
        try:
            import_module(name)
        except Exception as error:
            first = str(error).strip().splitlines()
            missing.append((name, first[0][:90] if first else type(error).__name__))
    print("checked %d third-party imports: %s" % (len(names), ", ".join(sorted(names))))
    for name, detail in missing:
        print("  MISSING %s — %s" % (name, detail))
    if missing:
        print("\ninstall them, or add them to the image's pip line:\n  %s" % " ".join(
            sorted({name for name, _ in missing})))
        return 1
    print("all resolvable")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())