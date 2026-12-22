"""Shared local environment source for the Boses Bantay app and backend."""
from pathlib import Path
import os
from dotenv import dotenv_values

BACKEND = Path(__file__).resolve().parent
PROJECT = BACKEND.parents[2]
DEFAULT_ENV_FILE = PROJECT.parent / ".env"
# What apply_runtime_config() itself put in the process. These are copies of the file,
# so they must not override it once the file changes (switching a model, for one).
_applied = {}


def shared_env_path():
    return Path(os.environ.get("BOSES_BANTAY_ENV_FILE") or DEFAULT_ENV_FILE).expanduser().resolve()


def normalize_values(shared=None, backend=None, mobile=None):
    shared = dict(shared or {})
    backend = dict(backend or {})
    mobile = dict(mobile or {})
    def pick(canonical, *fallbacks):
        value = shared.get(canonical)
        if value not in (None, ""):
            return value
        for fallback in fallbacks:
            if fallback not in (None, ""):
                return fallback
        return ""
    result = {
        "SUPABASE_URL": pick("BB_SUPABASE_URL", backend.get("SUPABASE_URL"), mobile.get("EXPO_PUBLIC_SUPABASE_URL")),
        "SUPABASE_ANON_KEY": pick("BB_SUPABASE_ANON_KEY", mobile.get("EXPO_PUBLIC_SUPABASE_ANON_KEY")),
        "SUPABASE_SERVICE_ROLE_KEY": pick("BB_SUPABASE_SERVICE_ROLE_KEY", backend.get("SUPABASE_SERVICE_ROLE_KEY")),
        "RAG_API_KEY": pick("BB_MOBILE_API_KEY", backend.get("RAG_API_KEY"), mobile.get("EXPO_PUBLIC_RAG_API_KEY")),
        "OLLAMA_HOST": pick("BB_OLLAMA_HOST", backend.get("OLLAMA_HOST"), "http://127.0.0.1:11434"),
        "WHISPER_SERVICE_DIR": pick("BB_WHISPER_SERVICE_DIR", backend.get("WHISPER_SERVICE_DIR")),
        "WHISPER_PYTHON": pick("BB_WHISPER_PYTHON", backend.get("WHISPER_PYTHON")),
        "VOICE_UPSTREAM_URL": pick("BB_VOICE_UPSTREAM_URL", backend.get("VOICE_UPSTREAM_URL"), "http://127.0.0.1:8000"),
        "VOICE_UPSTREAM_API_KEY": pick("BB_VOICE_UPSTREAM_API_KEY", backend.get("VOICE_UPSTREAM_API_KEY"), backend.get("RAG_API_KEY")),
        "WEB_ADMIN_ORIGINS": pick("BB_WEB_ADMIN_ORIGINS", "https://boses-bantay-web-admin.vercel.app,http://localhost:5173,http://localhost:5175"),
        "EXPO_PUBLIC_SUPABASE_URL": pick("BB_SUPABASE_URL", mobile.get("EXPO_PUBLIC_SUPABASE_URL"), backend.get("SUPABASE_URL")),
        "EXPO_PUBLIC_SUPABASE_ANON_KEY": pick("BB_SUPABASE_ANON_KEY", mobile.get("EXPO_PUBLIC_SUPABASE_ANON_KEY")),
        "EXPO_PUBLIC_RAG_API_URL": pick("BB_MOBILE_API_URL", mobile.get("EXPO_PUBLIC_RAG_API_URL")),
        "EXPO_PUBLIC_RAG_API_KEY": pick("BB_MOBILE_API_KEY", mobile.get("EXPO_PUBLIC_RAG_API_KEY"), backend.get("RAG_API_KEY")),
        "EXPO_PUBLIC_WHISPER_API_URL": pick("BB_WHISPER_API_URL", mobile.get("EXPO_PUBLIC_WHISPER_API_URL")),
        "EXPO_PUBLIC_WHISPER_API_KEY": pick("BB_WHISPER_API_KEY", mobile.get("EXPO_PUBLIC_WHISPER_API_KEY"), backend.get("VOICE_UPSTREAM_API_KEY"), backend.get("RAG_API_KEY")),
    }
    # Preserve optional backend tuning variables from process env or legacy config.
    for key in ("BB_SESSION_BACKEND", "BB_GATEWAY_MODE", "BB_OLLAMA_MODELS", "BB_HF_HOME", "BB_CHAT_MODEL", "BB_INGEST_MODEL", "BB_TL_TRANSLATOR", "BB_OPUS_DIR", "CHAT_KEEP_ALIVE", "CHAT_NUM_CTX", "CHAT_CONCISE_NUM_PREDICT", "SIMILARITY_THRESHOLD", "INDEX_FORMAT", "VOICE_LLM_MODEL", "WHISPER_MODEL", "WHISPER_DEVICE", "WHISPER_COMPUTE_TYPE", "WHISPER_LANGUAGE"):
        value = shared.get(key) or backend.get(key) or os.environ.get(key)
        if value not in (None, ""):
            result[key.removeprefix("BB_")] = value
    # Explicit process/deployment variables win over local file values.
    for key in tuple(result):
        if os.environ.get(key) and os.environ[key] != _applied.get(key):
            result[key] = os.environ[key]
    return {key: str(value) for key, value in result.items() if value not in (None, "")}


def load_runtime_config():
    shared = dotenv_values(shared_env_path())
    backend = dotenv_values(BACKEND / ".env")
    mobile = dotenv_values(PROJECT / ".env")
    return normalize_values(shared, backend, mobile)


def apply_runtime_config():
    config = load_runtime_config()
    # Do not overwrite deployment-level environment variables.
    for key, value in config.items():
        if key not in os.environ:
            os.environ[key] = _applied[key] = value
    return config
