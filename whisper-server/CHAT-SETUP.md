# Boses Bantay chatbot

Start the local services from this folder:

```powershell
.\start_chatbot.ps1
```

This starts the portable Ollama runtime, the existing Whisper/FastAPI backend on port 8000, and the existing ngrok domain in the background. Runtime files and logs are in C:\Users\Paul Braganza\OneDrive\Documents\ChatGPT\NEW BOSES BANTAY\runtime. Keep this computer online while testing in Expo Go.

The chatbot calls the existing Supabase public.match_document_chunks function for up to 12 candidates at a 0.50 cosine floor. Bilingual keyword/concept coverage reranks them, checks named subjects, and admits lower-scoring candidates only with corroborating lexical evidence. Unsupported subjects still fall back. Approved section text is embedded using nomic-embed-text:v1.5 (768 dimensions, search_document prefix); questions use the search_query prefix. The chatbot extracts complete relevant sentences/list entries verbatim. Multi-part questions can cite up to three sections from the strongest matching document. English/Filipino vocabulary and common typos are normalized for retrieval. Short follow-ups can use the previous user topic; explicit topic changes do not inherit stale context. Only the last four user questions are sent by the mobile client; conversation state is not persisted by the server. A 128-entry in-memory embedding cache speeds repeated questions; approved document retrieval runs on every request, so withdrawn documents are not served from an answer cache. A generation model is not required: it cannot rewrite fees, penalties or requirements. CPU embeddings avoid a GPU encoder timeout on this machine. The downloaded Qwen model remains available for the existing report extraction and summarization endpoints. Retrieved document_title and section_title appear as citations. Questions without sufficient document evidence receive the standard fallback.

Public Supabase settings come from the sibling mobile .env; server SUPABASE_URL and SUPABASE_ANON_KEY override them. The mobile chatbot uses the existing Whisper URL/key unless EXPO_PUBLIC_CHAT_API_URL or EXPO_PUBLIC_CHAT_API_KEY are set. Do not put private service-role keys in mobile variables.

The original documents were marked fully indexed but had no document_chunks rows. The repair builds missing vectors from their existing approved sections without changing their text. New uploaded documents must also be indexed by the document management backend; a status label alone does not create embeddings.

Checks: python -m unittest test_chat.py covers ranking, exact wording, wrong-fee prevention, list-item focus, multi-section citations, ambiguous questions, follow-up context and withdrawn-document behavior.
