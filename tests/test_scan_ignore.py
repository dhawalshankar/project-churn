from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase
from unittest.mock import patch

from churn_cli.scanner import scan


class ScanIgnoreTests(TestCase):
    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        for name in ("tests/unit/a.py", "app/tests/b.py", "app/migrations/c.py",
                     "other/migrations/d.py", "tests_old/e.py", "build/f.py", "main.py"):
            path = self.root / name
            path.parent.mkdir(parents=True, exist_ok=True)
            path.touch()

    def files(self, ignore, history=""):
        with patch("churn_cli.scanner.subprocess.run") as git:
            git.return_value.stdout = history
            paths = scan(str(self.root), extra_ignore=ignore)
        return [Path(p).relative_to(self.root).as_posix() for p in paths]

    def test_documented_folder_names_apply_at_any_depth(self):
        self.assertCountEqual(self.files({"tests/", "migrations/"}), ["main.py", "tests_old/e.py"])

    def test_relative_paths_only_skip_the_requested_subtree(self):
        for entry in ("app/migrations/", "app\\migrations\\", "./app//migrations"):
            with self.subTest(entry=entry):
                self.assertCountEqual(self.files({entry, "tests"}),
                                      ["main.py", "tests_old/e.py", "other/migrations/d.py"])

    def test_git_cannot_restore_ignored_files(self):
        history = ("tests/unit/a.py | 1 +\napp/migrations/c.py | 1 +\n"
                   "build/f.py | 1 +\ntests_old/e.py | 1 +\n")
        self.assertEqual(self.files({"tests/", "app/migrations"}, history),
                         ["tests_old/e.py", "main.py", "other/migrations/d.py"])

    def test_walk_includes_supported_languages_and_templates(self):
        sources = ("main.rs", "App.cs", "tasks.rb", "index.php", "main.c", "lib.h",
                   "widget.cc", "widget.cxx", "widget.hpp", ".env.example")
        for name in (*sources, ".env", "archive.zip"):
            (self.root / name).touch()
        self.assertCountEqual(self.files({"tests", "migrations"}),
                              [*sources, "main.py", "tests_old/e.py"])

    def test_git_priority_uses_same_allowlist(self):
        for name in ("main.rs", "build/generated.cs", ".env", "notes.txt"):
            (self.root / name).touch()
        history = ("notes.txt | 1 +\n.env | 1 +\n"
                   "main.rs | 1 +\nbuild/generated.cs | 1 +\n")
        self.assertEqual(self.files({"tests", "migrations"}, history),
                         ["main.rs", "main.py", "tests_old/e.py"])
