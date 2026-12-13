"""Configuration for Ollama RAG over the Documents page upload index."""
import os
from pathlib import Path
from shared_config import apply_runtime_config

ROOT = Path(__file__).resolve().parent
apply_runtime_config()
SUPABASE_URL = os.getenv("SUPABASE_URL", "").strip().rstrip("/")
SUPABASE_SERVICE_ROLE_KEY = os.getenv("SUPABASE_SERVICE_ROLE_KEY", "").strip()
# Public (anon/publishable) key: enough for stateless hosts, which act as the signed-in resident.
SUPABASE_ANON_KEY = os.getenv("SUPABASE_ANON_KEY", "").strip()
OLLAMA_HOST = os.getenv("OLLAMA_HOST", "http://localhost:11434").strip()
CHAT_MODEL = os.getenv("CHAT_MODEL", "qwen3:4b")
CHAT_THINK = False
CHAT_KEEP_ALIVE = os.getenv("CHAT_KEEP_ALIVE", "20m")
CHAT_NUM_CTX = max(2048, min(16384, int(os.getenv("CHAT_NUM_CTX", "6144"))))
CHAT_CONCISE_NUM_PREDICT = max(128, min(768, int(os.getenv("CHAT_CONCISE_NUM_PREDICT", "320"))))
EMBED_MODEL = os.getenv("CHAT_EMBED_MODEL", "nomic-embed-text")
EMBED_DIMENSIONS = 768
QUERY_EMBED_MODEL = EMBED_MODEL
QUERY_EMBED_DIMENSIONS = EMBED_DIMENSIONS
CHUNK_SIZE = 1500
CHUNK_OVERLAP = 200
TOP_K = 5
SIMILARITY_THRESHOLD = float(os.getenv("SIMILARITY_THRESHOLD", "0.2"))
DOCS_DIR = ROOT / "docs"
# This is the same index used by localhost:5173/knowledge-base uploads.
DOCUMENTS_TABLE = "rag_documents"
MATCH_FUNCTION = "match_rag_documents"
KNOWLEDGE_INDEX = "rag_documents"


def validate_supabase():
    if not SUPABASE_URL or not SUPABASE_SERVICE_ROLE_KEY:
        raise ValueError("Set BB_SUPABASE_URL and BB_SUPABASE_SERVICE_ROLE_KEY in the shared Boses Bantay .env.")
    if not SUPABASE_URL.startswith("https://"):
        raise ValueError("SUPABASE_URL must use HTTPS.")


def validate_supabase_public():
    """Stateless hosts need only the project URL and the public anon/publishable key."""
    if not SUPABASE_URL or not SUPABASE_ANON_KEY:
        raise ValueError("Set BB_SUPABASE_URL and BB_SUPABASE_ANON_KEY in the shared Boses Bantay .env.")
    if not SUPABASE_URL.startswith("https://"):
        raise ValueError("SUPABASE_URL must use HTTPS.")

# Bounded performance controls; no retrieval-answer caching.
EMBED_KEEP_ALIVE = os.getenv("EMBED_KEEP_ALIVE", "30m")
EMBED_BATCH_SIZE = max(1, min(64, int(os.getenv("EMBED_BATCH_SIZE", "16"))))
QUERY_CACHE_SIZE = max(0, min(1024, int(os.getenv("QUERY_CACHE_SIZE", "256"))))
QUERY_CACHE_TTL = max(0, min(3600, int(os.getenv("QUERY_CACHE_TTL", "1800"))))