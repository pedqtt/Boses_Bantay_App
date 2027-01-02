import os
OLLAMA_HOST = os.getenv("OLLAMA_HOST_URL", "http://127.0.0.1:11435")  # not Ollama's default 11434
CHAT_MODEL = os.getenv("CHAT_MODEL", "gemma4:e4b")
EMBED_MODEL = os.getenv("EMBED_MODEL", "bge-m3")
DOCS_DIR = os.getenv("DOCS_DIR", os.path.join(os.path.dirname(os.path.abspath(__file__)), ".private", "documents"))  # uploaded files; updates never touch this folder
DB_DIR = os.getenv("DB_DIR", os.path.join(os.path.dirname(__file__), "chroma_db"))
RETRIEVAL = os.getenv("RETRIEVAL", "hybrid")  # "vector" or "hybrid"
QUERY_CASE = os.getenv("QUERY_CASE", "shout")  # "off", "shout" (search a question that is mostly capitals in lower case) or "all"
TOP_K = int(os.getenv("TOP_K", "7"))
MAX_TURNS = int(os.getenv("MAX_TURNS", "10"))  # questions per chat before asking the user to start a new chat
REASONING = os.getenv("REASONING", "auto")  # qwen3:4b here is thinking-only: it must think (answers stay clean, but slower); others run with thinking off


def think():
    if REASONING == "auto":
        return True if CHAT_MODEL.startswith("qwen3:4b") else False
    return REASONING.lower() in ("1", "true", "yes")
EXPAND_TOP = int(os.getenv("EXPAND_TOP", "2"))   # how many top matches get their whole Article added
EXPAND_MAX = int(os.getenv("EXPAND_MAX", "4"))   # at most this many extra chunks


def extra_options():
    """gemma3:4b can get stuck repeating a word, so it gets a repeat penalty; the gemma4 models answer better without one."""
    return {"repeat_penalty": 1.1} if CHAT_MODEL.startswith("gemma3") else {}

# Where the passages live: "supabase" (table public.rag_v2_chunks, approved ones only) or "chroma" (a local folder, only for the tests in evals/).
VECTOR_STORE = os.getenv("VECTOR_STORE", "supabase")
MAX_UPLOAD = 25 * 1024 * 1024
KEEP_ALIVE = os.getenv("KEEP_ALIVE", "24h")  # how long the chat model stays loaded after a question; loading it again makes one person wait about 20 seconds
EMBED_KEEP = int(os.getenv("EMBED_KEEP", "86400"))  # the same for the search model, in seconds
BARANGAY = os.getenv("BARANGAY", "Milagrosa")
# Are the answers that staff published in the old Answers page still given? Off: the documents answer. The rows stay in the database.
PUBLISHED_ANSWERS = os.getenv("PUBLISHED_ANSWERS", "off") == "on"
# Up to three question buttons after an answer, made from what the documents state (services.py), in place of the ones the model writes. On in the test copy.
SERVICE_BUTTONS = os.getenv("SERVICE_BUTTONS", "on") == "on"
PORT = int(os.getenv("BOT_PORT", "8765"))  # the test copy runs beside the live bot on another one
# May the answers to the most asked questions be prepared and given without anyone publishing them? Off until the barangay says so.
AUTO_ANSWERS = os.getenv("AUTO_ANSWERS", "off") == "on"
NUM_CTX = int(os.getenv("NUM_CTX", "4096"))  # 6144 and up fail to load gemma4:e4b on the 8 GB card
CTX_CHARS = int(os.getenv("CTX_CHARS", "6500"))  # passages beyond this are left out, so the instructions and the answer always fit
