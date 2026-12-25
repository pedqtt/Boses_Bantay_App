"""Settings of the Chatbot API, read from the shared Boses Bantay .env."""
import os
from pathlib import Path
from shared_config import apply_runtime_config

ROOT = Path(__file__).resolve().parent
apply_runtime_config()
SUPABASE_URL = os.getenv("SUPABASE_URL", "").strip().rstrip("/")
SUPABASE_SERVICE_ROLE_KEY = os.getenv("SUPABASE_SERVICE_ROLE_KEY", "").strip()  # only hidden from the logs here
# Public (anon/publishable) key: enough for stateless hosts, which act as the signed-in resident.
SUPABASE_ANON_KEY = os.getenv("SUPABASE_ANON_KEY", "").strip()


def validate_supabase_public():
    """Stateless hosts need only the project URL and the public anon/publishable key."""
    if not SUPABASE_URL or not SUPABASE_ANON_KEY:
        raise ValueError("Set BB_SUPABASE_URL and BB_SUPABASE_ANON_KEY in the shared Boses Bantay .env.")
    if not SUPABASE_URL.startswith("https://"):
        raise ValueError("SUPABASE_URL must use HTTPS.")
