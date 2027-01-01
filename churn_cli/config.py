import json
import os
import pathlib
import tempfile

CONFIG_DIR = pathlib.Path.home() / ".churn"
CONFIG_FILE = CONFIG_DIR / "config.json"

class ConfigSaveError(OSError):
    """Raised when configuration cannot be persisted."""


DEFAULT_PROVIDER = "gemini"
SUPPORTED_PROVIDERS = ["gemini", "groq", "openai", "compatible"]
IMPLEMENTED_PROVIDERS = ["gemini", "groq", "openai", "compatible"]

DEFAULT_CONFIG = {
    "active_provider": DEFAULT_PROVIDER,
    "providers": {p: {"api_key": None} for p in SUPPORTED_PROVIDERS if p != "compatible"},
    "github_token": None,
    "theme": "dark",
    "telemetry": False,
}


def _migrate_old_format(data: dict) -> dict:
    """Old config.json was flat: {"GEMINI_API_KEY": "..."}.
    Migrate it into the new nested schema without losing the key."""
    if "providers" in data:
        return data  # already new format

    old_key = data.get("GEMINI_API_KEY")
    new_data = json.loads(json.dumps(DEFAULT_CONFIG))  # deep copy
    if old_key:
        new_data["providers"]["gemini"]["api_key"] = old_key
    return new_data


def load_config() -> dict:
    if not CONFIG_FILE.exists():
        return json.loads(json.dumps(DEFAULT_CONFIG))
    try:
        with open(CONFIG_FILE, "r", encoding="utf-8") as f:
            data = json.load(f)
    except Exception:
        return json.loads(json.dumps(DEFAULT_CONFIG))

    data = _migrate_old_format(data)

    # backfill any keys missing from an older config (e.g. new provider added later)
    merged = json.loads(json.dumps(DEFAULT_CONFIG))
    merged.update({k: v for k, v in data.items() if k != "providers"})
    merged["providers"].update(data.get("providers", {}))
    return merged


def save_config(cfg: dict):
    """Persist settings atomically so a failed write keeps existing credentials."""
    tmp_path = None
    try:
        CONFIG_DIR.mkdir(parents=True, exist_ok=True)
        # mkstemp uses restrictive permissions (0600) on POSIX.
        fd, tmp_path = tempfile.mkstemp(prefix=".config-", dir=CONFIG_DIR)
        with os.fdopen(fd, "w", encoding="utf-8") as file:
            json.dump(cfg, file, indent=2)
            file.flush()
            os.fsync(file.fileno())
        os.replace(tmp_path, CONFIG_FILE)
    except Exception as exc:
        raise ConfigSaveError(f"Could not save config to {CONFIG_FILE}: {exc}") from exc
    finally:
        if tmp_path is not None:
            try:
                os.unlink(tmp_path)
            except OSError:
                # Cleanup is best-effort; preserve the original write error.
                pass


def get_active_provider() -> str:
    return load_config().get("active_provider", DEFAULT_PROVIDER)


def set_active_provider(provider: str):
    if provider not in SUPPORTED_PROVIDERS:
        raise ValueError(f"Unknown provider: {provider}")
    cfg = load_config()
    cfg["active_provider"] = provider
    save_config(cfg)


def get_api_key(provider: str = None) -> str:
    """Env var takes precedence, e.g. GEMINI_API_KEY / GROQ_API_KEY / OPENAI_API_KEY."""
    key, _ = get_api_key_with_source(provider)
    return key


def get_api_key_with_source(
    provider: str | None = None, *, config: dict | None = None
) -> tuple[str, str | None]:
    """Return the effective provider key and its source using the same precedence as generation."""
    provider = provider or get_active_provider()
    env_key = os.getenv(f"{provider.upper()}_API_KEY")
    if provider == "compatible":
        # Compatible endpoints use only the key explicitly set for this server.
        env_key = (env_key or "").strip()
        return (env_key, "environment") if env_key else ("", None)
    if env_key:
        return env_key, "environment"
    cfg = load_config() if config is None else config
    key = cfg.get("providers", {}).get(provider, {}).get("api_key") or ""
    return key, "config" if key else None


def set_api_key(provider: str, key: str):
    if provider not in SUPPORTED_PROVIDERS:
        raise ValueError(f"Unknown provider: {provider}")
    cfg = load_config()
    cfg.setdefault("providers", {}).setdefault(provider, {})["api_key"] = key
    save_config(cfg)


def clear_api_key(provider: str):
    if provider not in SUPPORTED_PROVIDERS:
        raise ValueError(f"Unknown provider: {provider}")
    cfg = load_config()
    if provider in cfg.get("providers", {}):
        cfg["providers"][provider]["api_key"] = None
    save_config(cfg)


def get_github_token() -> str:
    """Env var takes precedence, e.g. GITHUB_TOKEN."""
    env_key = os.getenv("GITHUB_TOKEN")
    if env_key:
        return env_key
    cfg = load_config()
    return cfg.get("github_token") or ""


def set_github_token(token: str):
    cfg = load_config()
    cfg["github_token"] = token
    save_config(cfg)


def clear_github_token():
    cfg = load_config()
    cfg["github_token"] = None
    save_config(cfg)


def mask_key(key: str) -> str:
    if not key:
        return "(not set)"
    if len(key) <= 4:
        return "*" * len(key)
    return "*" * (len(key) - 4) + key[-4:]