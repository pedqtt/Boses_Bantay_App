# Boses Bantay chatbot services

The mobile chatbot uses Ollama (`qwen3:8b` for answers and `nomic-embed-text` for query embeddings) with Supabase as its vector database. It searches `rag_documents`, the same collection populated by the Documents page at `http://localhost:5173/knowledge-base`. The active/inactive chunk flags from that upload pipeline are honored. The mobile app and its EAS profiles do not route chatbot requests through Cloudflare.

## Start and configure

Use the desktop BosesBantay Services app or `services/chatbot/rag-bot/start_all.py` to start the services. The backend reads the Supabase service-role credential and mobile gateway key from the shared `.env`; these stay on the backend. The Expo app receives only the mobile gateway URL/key. The launcher checks for `qwen3:8b` and `nomic-embed-text`.

The backend must remain reachable for chat. Remote phones connect through the configured HTTPS tunnel; the laptop, Ollama, gateway, and tunnel need to be running. Restart the chatbot API after code changes, then restart Expo with `npx expo start -c` to pick up app config.

## Retrieval

Search always combines fuzzy keyword candidates with Ollama vector search, uses reciprocal rank fusion, and retrieves a broader candidate pool before ranking. The default similarity cutoff is lowered to reduce missed paraphrased and Tagalog/Taglish questions. If vector lookup is temporarily unavailable but useful keyword candidates exist, the chatbot can continue in keyword-only mode. Answers still use retrieved chunks and citations.

The separate `bb_search_chunks` index is not the source used by this localhost Documents upload page; it currently contains a different, smaller corpus. The app intentionally uses the five-file, 23-chunk `rag_documents` collection shown in the page.
