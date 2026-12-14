"""Regression tests for config persistence failures (issue #3)."""

import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from click.testing import CliRunner

from churn_cli import config
from churn_cli.main import cli


class ConfigPersistenceTests(unittest.TestCase):
    def setUp(self):
        self.temp_dir = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp_dir.cleanup)
        base = Path(self.temp_dir.name)
        # A directory at the config file path is deterministically unwritable,
        # even when the tests run as root.
        config_path = base / "config.json"
        config_path.mkdir()
        patch_dir = patch.object(config, "CONFIG_DIR", base)
        patch_file = patch.object(config, "CONFIG_FILE", config_path)
        patch_dir.start()
        patch_file.start()
        self.addCleanup(patch_dir.stop)
        self.addCleanup(patch_file.stop)

    def test_save_config_raises_an_explicit_error(self):
        with self.assertRaises(config.ConfigSaveError) as raised:
            config.save_config(config.load_config())
        self.assertIn("Could not save config", str(raised.exception))
        self.assertIsInstance(raised.exception.__cause__, OSError)

    def assert_command_failed(self, args, expected_success_message):
        result = CliRunner().invoke(cli, args)
        self.assertNotEqual(result.exit_code, 0, result.output)
        self.assertIn("Error: Could not save config", result.output)
        self.assertNotIn(expected_success_message, result.output)

    def test_config_set_does_not_claim_success(self):
        self.assert_command_failed(["config", "set", "theme", "light"], "theme set to")

    def test_provider_does_not_claim_success(self):
        self.assert_command_failed(["config", "provider", "openai"], "Active provider set")

    def test_auth_login_does_not_claim_success(self):
        with patch("churn_cli.main.questionary.password") as prompt:
            prompt.return_value.ask.return_value = "fake-test-key"
            self.assert_command_failed(["auth", "login", "--provider", "openai"], "updated successfully")

    def test_auth_github_does_not_claim_success(self):
        self.assert_command_failed(["auth", "github", "--token", "fake-test-token"], "GitHub token saved")

    def test_auth_logout_does_not_claim_success(self):
        self.assert_command_failed(["auth", "logout", "--provider", "openai"], "API key removed")

    def test_auth_github_logout_does_not_claim_success(self):
        self.assert_command_failed(["auth", "github", "--logout"], "GitHub token removed")


if __name__ == "__main__":
    unittest.main()
