# Barangay Bot

Answers residents in the mobile app and staff in the Web Admin from the approved barangay documents.
It is the only chatbot. Everything runs on this computer except the documents, which are in Supabase (`rag_v2_chunks`).

- Models (Ollama): `gemma4:e4b` writes the answers, `bge-m3` searches. The Services App downloads both.
- The Services App starts it with `start.py`, which installs the Python packages the first time. Address: http://127.0.0.1:8765, this computer only.
- `app.py` web service, `chat.py` search and prompts, `answer.py` answer layout and number checks, `chunking.py` and `ingest.py` documents, `supa.py` Supabase.
- A new document waits for approval. The bot uses it only after the Captain or a System Administrator approves it in the Web Admin.
- Adding, approving and removing documents need the server key, so they work only on the administrator's computer. Other computers read as the signed-in resident.
- `NUM_CTX` above 4096 does not load on an 8 GB graphics card.

Accuracy tests (`evals/`, not part of the installed app) use a local index. They also need `pip install langchain-chroma`:

    set VECTOR_STORE=chroma
    set DOCS_DIR=evals/unseen/dev
    set DB_DIR=.private/chroma_dev
    python ingest.py
    python evals/eval_unseen.py dev
