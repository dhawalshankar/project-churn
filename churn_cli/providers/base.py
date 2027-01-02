class BaseProvider:
    """Common interface every provider (Gemini, Groq, OpenAI, ...) must implement."""

    def get_client(self):
        raise NotImplementedError

    def call_model(self, prompt: str) -> str | None:
        """Send a prompt to the model and return its raw text response.

        Raises ProviderError on failure. Groq and OpenAI still return None
        until they are migrated.
        """
        raise NotImplementedError