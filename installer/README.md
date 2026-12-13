# Boses Bantay host installer (Phase 4)

Turns a fresh Windows computer into an approved Boses Bantay host.

## Build the download (administrator, on the computer that has the shared `.env`)

    services\chatbot\rag-bot\.venv\Scripts\python.exe installer\build_package.py

Creates `dist\BosesBantay-Host-Setup.zip`. It contains only the public Supabase
address and anon key (never the server key, the local API key or the Ngrok
token). The build stops if a server key is in the public slot or if any packaged
file contains a private value.

## Install on a new computer

1. Unzip, double-click `Setup-BosesBantay.cmd`.
2. It installs Ollama, Ngrok and FFmpeg (winget), creates the Python
   environments, writes the local `.env`, downloads the AI models and creates the
   desktop shortcut `Boses Bantay Services`.
3. Enter the one-time code from Web Admin > Services > Computers > Add computer
   (or press Enter and enter it later in the app: Setup > This computer).
4. Open the shortcut and press Start all.

Re-running setup is safe: finished steps are skipped and existing settings
(including the generated local key) are kept. `python setup_host.py --dry-run`
prints the plan without changing anything.

## Notes

* Install folder: `%LOCALAPPDATA%\BosesBantay` (same layout as the original setup:
  `boses-bantay-mobile\`, `whisper-server\`, `.env`).
* Computers with an NVIDIA GPU use Whisper `large-v3`; others use `small` on the
  CPU (faster to install, lower Tagalog accuracy). Change `WHISPER_MODEL` in the
  `.env` if needed.
* The Ngrok token is not installed locally; an approved computer receives it
  from Supabase Vault when it starts.
* The Expo card in the Services App is not usable on host-only computers (Node
  and the mobile project are not installed).
* The package is not code-signed, so Windows SmartScreen may ask to confirm.
