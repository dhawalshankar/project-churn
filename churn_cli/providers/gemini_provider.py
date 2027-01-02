import httpx
import questionary
from google import genai
from google.genai import errors, types
from . import base
from .errors import (
    ProviderAuthError,
    ProviderError,
    ProviderNetworkError,
    ProviderRateLimitError,
    ProviderResponseError,
    ProviderServerError,
)
from .. import config as cfgmod

PRIMARY_MODEL = "gemini-flash-latest"
FALLBACK_MODEL = "gemini-2.5-flash"


def _translate_error(exc: Exception) -> ProviderError:
    """Convert a Gemini SDK or network error into a provider-neutral one."""
    if isinstance(exc, httpx.TimeoutException):
        return ProviderNetworkError("The request to Gemini timed out.")
    if isinstance(exc, httpx.TransportError):
        return ProviderNetworkError("Could not reach Gemini. Check your internet connection.")

    code = exc.code
    message = exc.message or "no details given"

    # Gemini reports an invalid key as 400, not 401.
    if code in (401, 403) or (code == 400 and "api key" in message.lower()):
        return ProviderAuthError(
            f"Gemini rejected your API key or its permissions: {message}\n"
            "To update the key, run: churn auth login --provider gemini"
        )
    if code == 429:
        return ProviderRateLimitError(f"Gemini rate limit or quota reached: {message}")
    if code in (408, 504):
        return ProviderNetworkError("The request to Gemini timed out.")
    if code >= 500:
        return ProviderServerError(f"Gemini server error ({code}): {message}")
    return ProviderError(f"Gemini rejected the request ({code}): {message}")


def _extract_text(response) -> str:
    """Return the response text, rejecting blocked, cut-off, or empty responses."""
    candidate = response.candidates[0] if response.candidates else None
    reason = candidate.finish_reason if candidate else None

    if reason == types.FinishReason.MAX_TOKENS:
        raise ProviderResponseError("Gemini's response was cut off at the output token limit.")
    if reason not in (None, types.FinishReason.STOP):
        raise ProviderResponseError(f"Gemini stopped without a complete response ({reason.name}).")

    text = (response.text or "").strip()
    if not text:
        raise ProviderResponseError("Gemini returned a blocked or empty response.")
    return text


class GeminiProvider(base.BaseProvider):
    def __init__(self):
        self._client = None

    def get_client(self):
        if self._client is None:
            api_key = cfgmod.get_api_key("gemini")
            if not api_key:
                print("🔑 Gemini API key not found.")
                api_key = questionary.password("Enter your Gemini API Key:").ask()
                if not api_key:
                    raise ProviderAuthError("Gemini API Key is required.")
                cfgmod.set_api_key("gemini", api_key)
                print("💾 API Key stored successfully! You won't have to enter it again.")
            self._client = genai.Client(api_key=api_key)
        return self._client

    def _generate(self, model: str, prompt: str) -> str:
        client = self.get_client()
        try:
            response = client.models.generate_content(model=model, contents=prompt)
        except (errors.APIError, httpx.TransportError) as exc:
            raise _translate_error(exc) from exc
        return _extract_text(response)

    def call_model(self, prompt: str) -> str:
        try:
            return self._generate(PRIMARY_MODEL, prompt)
        except ProviderServerError as exc:
            if getattr(exc.__cause__, "code", None) != 503:
                raise
            print(f"\n⚠️  {PRIMARY_MODEL} is experiencing high demand. Stepping down to {FALLBACK_MODEL}...")
            return self._generate(FALLBACK_MODEL, prompt)
