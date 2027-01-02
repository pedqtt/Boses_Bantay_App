# Chatbot and Services App

- `bot-v2/` is the Barangay Bot (port 8765). It answers from the approved documents with `gemma4:e4b` and searches with `bge-m3`.
- `rag-bot/` is the Services App (desktop window), the Chatbot API for the mobile app (port 8503) and the voice gateway to Whisper (`/transcribe` only).

Only these models are installed and used: `gemma4:e4b`, `bge-m3`, and a Whisper model (`large-v3`, or `small` on computers without an NVIDIA card).
Start everything from the Services App, or with `rag-bot/start_all.py`. Tests: `python -m unittest discover` in `rag-bot/`.
