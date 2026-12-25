# Boses Bantay Services App

The desktop app and the local services that let this computer serve residents. The folder keeps its old name (`rag-bot`) because installed computers update in place.

| Service | Port | What it does |
| --- | --- | --- |
| Ollama | 11434 or 11435 | Runs the AI models (`gemma4:e4b`, `bge-m3`) |
| Barangay Bot | 8765 | Answers from the approved documents. Code: `../bot-v2` |
| Chatbot API | 8503 | `mobile_api.py`: checks the sign-in, keeps the chat session, forwards questions to the Barangay Bot and recordings to Whisper |
| Whisper | 8000 | Voice reports. See [TRANSCRIPTION.md](TRANSCRIPTION.md) |
| Ngrok | | The shared public address |

- Start the app with `Boses Bantay Controls.cmd`. **Start all** turns everything on. The Barangay Bot also comes on with Ollama or the Chatbot API.
- There is no second chatbot behind it: when the Barangay Bot is off, the mobile app says it is not available.
- `menu_kb.json` holds the greeting and category names that the mobile app shows.
- Questions and answers are never written to the logs. Settings and keys are in the shared `.env`, outside this repository.

Tests:

    .venv\Scripts\python.exe -m unittest discover
