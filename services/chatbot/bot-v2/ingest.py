"""Reads PDF, TXT and MD files, cuts them into passages and stores them.

add(path)   one document into Supabase as 'pending' (what the Web Admin page uses)
run()       everything in DOCS_DIR into a local index; only for the accuracy tests (VECTOR_STORE=chroma)"""
import glob, os
from langchain_core.documents import Document
from langchain_ollama import OllamaEmbeddings
import config, chunking


def read(path):
    ext = os.path.splitext(path)[1].lower()
    if ext == ".pdf":
        from pypdf import PdfReader
        return [Document(page_content=p.extract_text() or "", metadata={"source": path, "page": n}) for n, p in enumerate(PdfReader(path).pages)]
    if ext in (".txt", ".md"):
        with open(path, encoding="utf-8-sig", errors="replace") as f:
            return [Document(page_content=f.read(), metadata={"source": path, "page": 0})]
    return []


def _embedder():
    return OllamaEmbeddings(model=config.EMBED_MODEL, base_url=config.OLLAMA_HOST)


def add(path):
    """Returns the number of sections stored. 0 means no readable text was found, and nothing was changed."""
    import supa
    name, chunks = os.path.basename(path), chunking.chunk_all(read(path))
    if not chunks:
        return 0
    vectors = _embedder().embed_documents([c.page_content for c in chunks])
    if any(len(v) != 1024 for v in vectors):
        raise ValueError("The search model must give 1024 numbers.")
    supa.replace(name, [{"barangay": config.BARANGAY, "source": name, "page": c.metadata.get("page", 0) + 1, "heading": c.metadata.get("heading"), "content": c.page_content,
                         "embedding": "[" + ",".join(f"{x:.6f}" for x in v) + "]", "approval": "pending", "is_sample": False} for c, v in zip(chunks, vectors)])
    return len(chunks)


def run():
    from langchain_chroma import Chroma
    paths = sorted(p for p in glob.glob(os.path.join(config.DOCS_DIR, "**", "*"), recursive=True) if os.path.isfile(p))
    chunks = chunking.chunk_all([d for p in paths for d in read(p)])
    try: Chroma(persist_directory=config.DB_DIR, embedding_function=_embedder()).delete_collection()
    except Exception: pass
    if chunks:
        Chroma.from_documents(chunks, _embedder(), persist_directory=config.DB_DIR)
    print(f"{len(paths)} files -> {len(chunks)} passages -> {config.DB_DIR}")
    return len(chunks)


if __name__ == "__main__":
    run()
