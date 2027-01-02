"""Provider-neutral errors shared by every AI provider."""

class GenerationError(RuntimeError):
    """The provider did not return a usable response."""

class ProviderError(GenerationError):
    """Base class for failures while calling an AI provider."""
    retryable = False
    
    def __init__(self, message:str , *,retry_after:float | None = None):
        super().__init__(message)
        self.retry_after = retry_after
    
class ProviderAuthError(ProviderError):
    """Missing or rejected API key, or invalid configuration."""

class ProviderRateLimitError(ProviderError):
    """Too many requests."""
    
    retryable = True

class ProviderNetworkError(ProviderError):
    """Timeout or connection failure."""
    retryable = True
        
class ProviderServerError(ProviderError):
    """Temporary failure on the provider's side (5xx)."""
    retryable = True

class ProviderResponseError(ProviderError):
    """Blocked, empty, or cut-off response."""
