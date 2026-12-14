"""Regressions for provider failures and cache consistency (issue #2)."""

import json
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase
from unittest.mock import patch

from click.testing import CliRunner

from churn_cli.generator import GenerationError, generate, generate_docs
from churn_cli.main import cli
from churn_cli.output import CACHE_FILENAME


class GenerationValidationTests(TestCase):
    def test_missing_interview_response_raises(self):
        with patch("churn_cli.generator._call_model", return_value=None):
            with self.assertRaises(GenerationError):
                generate("code", "mid", n=1)

    def test_malformed_interview_json_raises(self):
        with patch("churn_cli.generator._call_model", return_value="{oops"):
            with self.assertRaises(GenerationError):
                generate("code", "mid", n=1)

    def test_invalid_interview_schema_raises(self):
        with patch("churn_cli.generator._call_model", return_value='{"mid": []}'):
            with self.assertRaises(GenerationError):
                generate("code", "mid", n=1)

    def test_missing_document_response_raises(self):
        with patch("churn_cli.generator._call_model", return_value=None):
            with self.assertRaises(GenerationError):
                generate_docs("code", "readme", "project")

    def test_empty_or_invalid_document_raises(self):
        for response in ["", "   ", "text without a title", "```markdown\n```"]:
            with self.subTest(response=response):
                with patch("churn_cli.generator._call_model", return_value=response):
                    with self.assertRaises(GenerationError):
                        generate_docs("code", "readme", "project")


class CacheConsistencyTests(TestCase):
    def setUp(self):
        self.temp = TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.out = self.root / "docs"
        self.out.mkdir()
        (self.out / "README.md").write_text("# Original readme\n")
        (self.out / CACHE_FILENAME).write_text(json.dumps({"readme": {"hash": "old"}}))

    def run_docs(self):
        with patch("churn_cli.main.scan", return_value=["fake.py"]), patch(
            "churn_cli.main.compress", return_value="changed code"
        ):
            return CliRunner().invoke(
                cli, ["docs", str(self.root), "--only", "readme,prd", "--output", str(self.out)]
            )

    def test_failed_second_document_keeps_files_and_cache(self):
        original_cache = (self.out / CACHE_FILENAME).read_bytes()
        with patch("churn_cli.main.generate_docs", side_effect=["# New readme", GenerationError("provider offline")]):
            result = self.run_docs()
        self.assertNotEqual(result.exit_code, 0)
        self.assertIn("provider offline", result.output)
        self.assertEqual((self.out / "README.md").read_text(), "# Original readme\n")
        self.assertFalse((self.out / "PRD.md").exists())
        self.assertEqual((self.out / CACHE_FILENAME).read_bytes(), original_cache)

    def test_successful_retry_writes_documents_and_cache(self):
        with patch("churn_cli.main.generate_docs", side_effect=["# New readme", "# New PRD"]):
            result = self.run_docs()
        self.assertEqual(result.exit_code, 0, result.output)
        self.assertEqual((self.out / "README.md").read_text(), "# New readme")
        self.assertEqual((self.out / "PRD.md").read_text(), "# New PRD")
        cache = json.loads((self.out / CACHE_FILENAME).read_text())
        self.assertEqual(cache["readme"]["hash"], cache["prd"]["hash"])

    def test_interview_failure_does_not_replace_output(self):
        path = self.root / "interview.md"
        path.write_text("Previous output")
        with patch("churn_cli.main.scan", return_value=["fake.py"]), patch(
            "churn_cli.main.compress", return_value="code"
        ), patch("churn_cli.main.generate", side_effect=GenerationError("bad JSON")):
            result = CliRunner().invoke(
                cli, ["interview", str(self.root), "--level", "mid", "--output", str(path)]
            )
        self.assertNotEqual(result.exit_code, 0)
        self.assertEqual(path.read_text(), "Previous output")
