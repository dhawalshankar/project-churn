from unittest import TestCase
from unittest.mock import Mock

import httpx
from google.genai import errors , types

from churn_cli.providers.errors import(
    ProviderAuthError,
    ProviderNetworkError,
    ProviderRateLimitError,
    ProviderResponseError,
    ProviderServerError
)

from churn_cli.providers.gemini_provider import GeminiProvider

def api_error(code , message = "test error"):
    cls = errors.ServerError if code >= 500 else errors.ClientError
    return cls(code , {"error" : {"code":code,"message":message}})

def reply(text , reason="STOP"):
    content = types.Content(parts=[types.Part(text=text)])
    return types.GenerateContentResponse(
        candidates=[types.Candidate(content=content,finish_reason=reason)]
    )
    
def fake_gemini(*results):
    provider = GeminiProvider()
    provider._client= Mock()
    provider._client.models.generate_content.side_effect = results
    return provider


class GeminiErrorTests(TestCase):
    def test_failures_become_typed_errors(self):
        cases = [
            (api_error(400, "API key not valid"), ProviderAuthError),
            (api_error(429), ProviderRateLimitError),
            (api_error(500), ProviderServerError),
            (api_error(504), ProviderNetworkError),
            (httpx.ConnectError("offline"), ProviderNetworkError),
        ]

        for failure, expected in cases:
            with self.subTest(expected=expected.__name__):
                with self.assertRaises(expected):
                    fake_gemini(failure).call_model("prompt")

    def test_cut_off_response_is_rejected(self):
        with self.assertRaises(ProviderResponseError):
            fake_gemini(reply("# Half a doc", "MAX_TOKENS")).call_model("prompt")

    def test_normal_reply_returns_text(self):
        self.assertEqual(fake_gemini(reply(" hello ")).call_model("prompt"), "hello")

    def test_503_uses_fallback_model(self):
        provider = fake_gemini(api_error(503), reply("from fallback"))
        self.assertEqual(provider.call_model("prompt"), "from fallback")

    def test_ctrl_c_is_not_swallowed(self):
        with self.assertRaises(KeyboardInterrupt):
            fake_gemini(KeyboardInterrupt()).call_model("prompt")
