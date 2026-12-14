"""Project boundary regressions for symlinked source files."""

import os
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase
from unittest.mock import patch

from churn_cli.scanner import scan
from churn_cli.compressor import compress


class ScanBoundaryTests(TestCase):
    def setUp(self):
        self.tmp = TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name) / "project"
        self.root.mkdir()
        self.outside = Path(self.tmp.name) / "outside.py"
        self.outside.write_text("PRIVATE_OUTSIDE_CONTENT = 42\n")
        self.inside = self.root / "inside.py"
        self.inside.write_text("SAFE_INSIDE_CONTENT = 12\n")
        try:
            (self.root / "external.py").symlink_to(self.outside)
            (self.root / "internal.py").symlink_to(self.inside)
        except (OSError, NotImplementedError) as exc:
            self.skipTest(f"Symlinks unavailable on this platform: {exc}")

    def test_scan_excludes_symlinks(self):
        with patch("churn_cli.scanner.get_git_important_files", return_value=[]):
            files = scan(str(self.root))
        self.assertEqual(files, [str(self.inside)])

    def test_git_priority_cannot_reintroduce_external_symlinks(self):
        # The scanner must validate git-prioritized paths too.
        with patch(
            "churn_cli.scanner.get_git_important_files",
            return_value=[str(self.root / "external.py")],
        ):
            # Defend even if callers supply unsafe candidate paths.
            files = scan(str(self.root))
        self.assertEqual(files[0], str(self.inside))
        self.assertNotIn(str(self.root / "external.py"), files)

    def test_compressor_revalidates_even_untrusted_file_lists(self):
        paths = [str(self.root / "external.py"), str(self.inside)]
        content = compress(paths, base_dir=str(self.root))
        self.assertNotIn("PRIVATE_OUTSIDE_CONTENT", content)
        self.assertIn("SAFE_INSIDE_CONTENT", content)

    def test_compressor_rejects_direct_external_path(self):
        content = compress([str(self.outside)], base_dir=str(self.root))
        self.assertNotIn("PRIVATE_OUTSIDE_CONTENT", content)
        self.assertEqual(content, "")
