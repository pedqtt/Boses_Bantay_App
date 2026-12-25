# Boses Bantay: project context for Claude Code

Last updated 2026-12-25. Never print, copy or ask for secret values; refer only to secret NAMES and
where they are stored. No destructive Git, no Supabase migrations, no commit/push unless the user asks.
Never use computer use / screen control unless the user explicitly asks.

## The three parts
- Mobile app (this repo): Expo app plus the local Services App under `services/chatbot/rag-bot/`.
  Branch `feature/redundant-services` (pushed to `pedqtt/Boses_Bantay_App`).
- Web Admin (separate repo): `..\BosesBantay-Web-Admin` (sibling folder),
  React/Vite, remote `Alttabs25/BosesBantay-Web-Admin`, branch `feature/computer-registry` (pushed). Add it with `/add-dir`.
- Whisper worker (separate folder, read-only for Claude): `..\whisper-server` (sibling folder).
- Supabase project id `biaqsosjorxklbtptdqy`. Shared config file: `..\.env` next to this repo (public URL and anon key only are used by tools).

## Goal and design (done through Phase 4)
Make the Services App easy to host on several computers: one shared public address, redundancy (if one
computer is down another serves), free tools only, only staff-approved computers may host.
- There is one chatbot, the Barangay Bot in `services/chatbot/bot-v2/` (LangChain, port 8765, `gemma4:e4b` + `bge-m3`, 4096 context). Its documents are in
  Supabase `rag_v2_chunks`; only approved ones are used. `rag-bot/` holds the Services App and the Chatbot API (`mobile_api.py`, port 8503), which forwards
  questions through `bot_client.py`. The first chatbot (qwen3 + nomic, `kb_*` tables) was removed from the code on 2026-12-25; its Supabase data was kept.
- `bot-v2/start.py` makes the bot's own `.venv` on the first start. The chat model setting is `BB_BOT_MODEL` (`BB_CHAT_MODEL` belonged to the first chatbot).
- Only the administrator's computer has the service-role key. Other hosts read the documents as the signed-in resident, which needs a read policy on `rag_v2_chunks`.
- Shared address: Ngrok free dev domain with endpoint pooling (`ngrok http 8503 --url <domain> --pooling-enabled`), max 3 agents.
- Gateway `BB_GATEWAY_MODE=legacy|stateless` (default legacy). Stateless keeps chat sessions in Supabase (`bb_chat_sessions`, optimistic locking), resident login token as Bearer.
- Node enrollment: staff makes a one-time code in Web Admin (Services > Computers > Add computer, 15 min); the computer enrolls, receives gateway config and the Ngrok token from Supabase Vault (`bb_ngrok_authtoken`), sends a heartbeat every 20 s. Local identity is DPAPI-encrypted in `.private/node-identity.bin`.
- A computer joins the pooled tunnel only while its gateway, the Barangay Bot and Ollama are healthy (`pool_tunnel.py`); the mobile app reads the address at runtime (`lib/api/gatewayUrl.ts`) and retries once on tunnel failure.
- Migrations 20261213000100..000500 are applied live and recorded (sessions, knowledge read, roles lock, service_nodes, ngrok token setter).

## Installer (Phase 4), in `installer/`
- `setup_gui.py` window (same look as the Services App) over `setup_host.py` (`run_setup`); `build_package.py` makes `dist/BosesBantay-Host-Setup.zip`
  (public Supabase settings only, secret scan); `build_exe.py` wraps it with Windows IExpress into `dist/BosesBantay-Setup.exe`;
  `Build-Setup-App.cmd` runs both. A built copy is committed at `installer/downloads/BosesBantay-Setup.exe`.
- Install is self-contained in `%LOCALAPPDATA%\BosesBantay` (or the folder chosen): own Ollama on port 11435, models in `models\ollama`
  and `models\huggingface` (copied if found on the computer, else downloaded), own venvs, `.env` with a generated local key.
- When setup finishes it opens the Services App; the desktop shortcut starts it with pythonw. Opening the exe again on an installed computer opens the app (setup re-runs only for a newer package; marker `.private/install-complete.json`).
- Tests: `python -m unittest installer.test_installer installer.test_setup_gui` style, run from `installer/`, plus `python -m unittest discover` in `services/chatbot/rag-bot/`. All pass (2026-12-25).

## NOT verified yet (needs a real Windows run)
winget installs, model download/copy, shortcut, the installer window's look, hand-off to the app, DPAPI, enrollment and heartbeat against live Supabase,
pooled tunnel with two computers, APK behaviour, Vite build. The C: drive has little free space (about 25 GB); install to another drive.

## Next steps
1. Run `BosesBantay-Setup.exe` on a computer and report what the window shows; fix anything found.
2. Enroll the laptop, Start all; test a second computer. Run ONE host at a time until stateless mode is on everywhere and a new APK is built.
3. Redeploy the Web Admin on Vercel so the Computers panel works outside localhost.
4. Phase 5 cleanup: legacy BB_CHAT_API / Cloudflare vars and docs, privacy notice for chats stored in Supabase, recreate `docs/local-stack.env.example`.
5. Decide which staff roles may create enrollment codes. Rotate the old key in `whisper-server\RUNNING.md` if still in use (never repeat it).
6. Optional: GitHub Release for the exe (needs the repo owner's account), code signing, bundle the tools.

## Working notes
- Git in a sandboxed shell: `git -c safe.directory=* -c core.autocrlf=true -c core.filemode=false --no-optional-locks`. Commits so far were authored "Claude <noreply@anthropic.com>".
- Helper scripts left untracked on purpose: `Push-To-GitHub.cmd`, `Publish-Release.cmd` (mobile), `_START-WEB-ADMIN.cmd` (Web Admin).
- The user's GitHub push login differs from the in-app browser account (braganzapaul2405-svg has no write access to `pedqtt/Boses_Bantay_App`).
