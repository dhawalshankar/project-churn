"""Offline CLI regressions for effective provider credentials (issue #10)."""

import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from click.testing import CliRunner

from churn_cli import config
from churn_cli.main import cli


class AuthStatusTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        root = Path(tmp.name)
        for context in (
            patch.object(config, "CONFIG_DIR", root),
            patch.object(config, "CONFIG_FILE", root / "config.json"),
            patch.dict(os.environ, {}, clear=True),
        ):
            context.start()
            self.addCleanup(context.stop)

    def auth_status(self):
        result = CliRunner().invoke(cli, ["auth", "status"])
        self.assertEqual(result.exit_code, 0, result.output)
        return result.output, {
            line.split(":", 1)[0].strip(): line.split(":", 1)[1].strip()
            for line in result.output.splitlines()
            if ":" in line
        }

    def test_environment_config_and_unset_sources(self):
        env_key = "fake-environment-1234"
        config_key = "fake-stored-5678"
        os.environ["GEMINI_API_KEY"] = env_key
        config.set_api_key("groq", config_key)

        output, rows = self.auth_status()
        self.assertEqual(rows["Gemini"], f"{config.mask_key(env_key)} (environment) (active)")
        self.assertEqual(rows["Groq"], f"{config.mask_key(config_key)} (config)")
        self.assertEqual(rows["Openai"], "(not set)")
        self.assertNotIn(env_key, output)
        self.assertNotIn(config_key, output)

    def test_environment_overrides_config_and_empty_environment_falls_back(self):
        config_key = "fake-stored-1234"
        env_key = "fake-environment-5678"
        config.set_api_key("openai", config_key)
        config.set_active_provider("openai")
        os.environ["OPENAI_API_KEY"] = env_key

        output, rows = self.auth_status()
        self.assertEqual(config.get_api_key("openai"), env_key)
        self.assertEqual(rows["Openai"], f"{config.mask_key(env_key)} (environment) (active)")
        self.assertNotIn(config_key, output)
        self.assertNotIn("1234", rows["Openai"])
        self.assertNotIn(env_key, output)

        os.environ["OPENAI_API_KEY"] = ""
        output, rows = self.auth_status()
        self.assertEqual(config.get_api_key("openai"), config_key)
        self.assertEqual(rows["Openai"], f"{config.mask_key(config_key)} (config) (active)")
        self.assertNotIn(config_key, output)


if __name__ == "__main__":
    unittest.main()
