# -*- coding: utf-8 -*-
"""The build-time guard that keeps a missing package from reaching the image."""
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
sys.path.insert(0, str(ROOT / "src"))

import check_runtime_imports


class CollectTests(unittest.TestCase):
    def test_relative_imports_are_not_modules(self):
        names = check_runtime_imports.collected()
        self.assertNotIn("", names)
        self.assertNotIn(".", names)
        for name in names:
            self.assertFalse(name.startswith("."), name)

    def test_the_known_runtime_packages_are_found(self):
        names = check_runtime_imports.collected()
        for expected in ("fastmcp", "httpx", "playwright", "playwright_stealth",
                         "py_mini_racer", "websockets"):
            self.assertIn(expected, names)

    def test_the_standard_library_is_left_out(self):
        names = check_runtime_imports.collected()
        for expected in ("asyncio", "json", "re", "os", "pathlib", "typing",
                         "dataclasses", "urllib", "hashlib", "base64", "tempfile",
                         "uuid", "functools", "contextlib", "time", "random"):
            self.assertNotIn(expected, names)

    def test_a_source_directory_is_walked(self):
        source = ROOT / "src" / "douyin_mcp"
        self.assertTrue(source.is_dir())
        self.assertIn("httpx", check_runtime_imports.collected(source))


class MainTests(unittest.TestCase):
    def test_everything_resolves_where_this_runs(self):
        self.assertEqual(check_runtime_imports.main(), 0)

    def test_a_missing_package_is_reported(self):
        class Fake:
            """One file importing something nobody installed."""

        directory = ROOT / ".tmp" / "checker-fixture"
        directory.mkdir(parents=True, exist_ok=True)
        (directory / "thing.py").write_text(
            "import douyin_mcp_made_up_pkg\nfrom .sibling import x\n", encoding="utf-8")
        try:
            names = check_runtime_imports.collected(directory)
            self.assertEqual(names, {"douyin_mcp_made_up_pkg"})
        finally:
            (directory / "thing.py").unlink(missing_ok=True)


class DockerfileTests(unittest.TestCase):
    def test_the_image_installs_every_imported_package(self):
        text = (ROOT / "Dockerfile").read_text(encoding="utf-8")
        pip_line = [line for line in text.splitlines() if "pip install" in line
                    and "fastmcp" in line]
        self.assertEqual(len(pip_line), 1, "one explicit runtime pip line")
        for expected in ("fastmcp", "httpx", "playwright", "playwright-stealth",
                         "py-mini-racer", "websockets"):
            self.assertIn(expected, pip_line[0], "%s missing from the image" % expected)

    def test_the_check_runs_during_the_build(self):
        text = (ROOT / "Dockerfile").read_text(encoding="utf-8")
        self.assertIn("COPY scripts/check_runtime_imports.py", text)
        self.assertIn("python scripts/check_runtime_imports.py", text)
        self.assertLess(text.index("check_runtime_imports.py"),
                        text.index("pip install --no-deps ."))

    def test_pyproject_and_the_image_agree(self):
        text = (ROOT / "pyproject.toml").read_text(encoding="utf-8")
        line = [row for row in text.splitlines() if row.startswith("dependencies")][0]
        for expected in ("fastmcp", "httpx", "playwright", "playwright-stealth",
                         "py-mini-racer", "websockets"):
            self.assertIn(expected, line)


if __name__ == "__main__":
    unittest.main()