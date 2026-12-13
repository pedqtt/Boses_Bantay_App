# Whisper server (Boses Bantay)

Standalone transcription service — not part of the Expo app, runs on your
own machine (or later, the barangay's GPU box).

## Setup

```bash
cd whisper-server
python -m venv venv
venv\Scripts\activate        # Windows
pip install -r requirements.txt
```

You'll also need `ffmpeg` installed and on your PATH (faster-whisper uses it
to decode audio). On Windows, easiest path is `winget install ffmpeg` or
download from ffmpeg.org and add it to PATH manually.

## Run

```bash
uvicorn app:app --host 0.0.0.0 --port 8000
```

First run downloads the model (large-v3 is ~3GB) — expect it to sit there
for a bit before printing "Model loaded. Ready."

## Connect the mobile app to it (same Wi-Fi)

1. Find your laptop's local IP:
   - Windows: `ipconfig` → look for "IPv4 Address" under your active Wi-Fi adapter (something like `192.168.1.42`)
2. In `boses-bantay-mobile/.env` (copy from `.env.example` if you haven't):
   ```
   EXPO_PUBLIC_WHISPER_API_URL=http://192.168.1.42:8000
   ```
3. Restart Expo (`npx expo start -c`) — env vars are only read at startup.
4. Your phone and laptop need to be on the same Wi-Fi network.

## Connect from anywhere (no shared Wi-Fi needed)

The server itself doesn't move — it still runs on your laptop, `uvicorn`
and all. A tunnel just gives that laptop a public HTTPS URL for as long as
it's running, so the app can reach it over any internet connection, not
just your home/school Wi-Fi. Both options below are free with no domain to
buy; the difference is whether the URL stays the same across restarts.

**0. Set an API key on the server first, either way.** Once the URL is
public, anyone who finds it can hit your GPU with transcription requests —
the same `/transcribe` endpoint that used to be safe behind "you have to be
on my Wi-Fi." Pick a random string and set it before you expose anything:

```bash
set WHISPER_API_KEY=your-random-string-here    # Windows (cmd)
$env:WHISPER_API_KEY="your-random-string-here"  # Windows (PowerShell)
uvicorn app:app --host 0.0.0.0 --port 8000
```

Leaving it unset keeps auth off, which is fine as long as you're only ever
testing over Wi-Fi — never leave it unset once the server is tunneled.

### Option A: ngrok free static domain (recommended — permanent, free, no domain purchase)

Every free ngrok account gets one permanent subdomain (like
`abc123xyz.ngrok-free.dev`) that's yours for as long as the account exists —
it does NOT change when you restart the tunnel, unlike Option B below.

1. Sign up free at [ngrok.com](https://ngrok.com) — email only, no card.
2. Install it:
   ```bash
   winget install ngrok.ngrok
   ```
3. From the ngrok dashboard, copy your auth token, then:
   ```bash
   ngrok config add-authtoken <your-token>
   ```
4. Under **Domains** in the dashboard, find your free static domain
   (assigned automatically, or claim one if it's not shown yet).
5. Start the tunnel, pointed at your already-running whisper-server, using
   that fixed domain:
   ```bash
   ngrok http --url=abc123xyz.ngrok-free.dev 8000
   ```

**Point the app at it**, in `boses-bantay-mobile/.env` — set this once, it
never needs to change again:

```
EXPO_PUBLIC_WHISPER_API_URL=https://abc123xyz.ngrok-free.dev
EXPO_PUBLIC_WHISPER_API_KEY=your-random-string-here
```

Restart Expo (`npx expo start -c`) to pick it up.

### Option B: Cloudflare quick tunnel (no signup, but URL changes every restart)

No account at all, fastest to try once, but you'll re-paste a new URL into
`.env` every time you restart it — see Option A instead if that'll be
annoying.

```bash
winget install --id Cloudflare.cloudflared
cloudflared tunnel --url http://localhost:8000
```

It prints a random URL like `https://some-random-words.trycloudflare.com`.
Put that in `.env` the same way as above, restart Expo, repeat next time
the URL changes.

**Notes:**
- Whichever option you use, both `uvicorn` and the tunnel process (`ngrok`
  or `cloudflared`) need to keep running on your laptop — this is still
  your machine serving requests, just reachable publicly now. Close either
  one and the app falls back to failing requests (or leave
  `EXPO_PUBLIC_WHISPER_API_URL` blank to fall back to mock transcripts
  while the server's off).
- If you later want a fully custom domain (e.g. `whisper.bosesbantay.com`)
  instead of an `ngrok-free.dev`/`trycloudflare.com` one, that needs an
  actual domain you own plus either ngrok's paid plan or a Cloudflare named
  tunnel — not required for anything above, only cosmetic.

## Test it directly (without the app)

```bash
curl -X POST http://localhost:8000/transcribe -F "file=@some-audio.m4a"
```

## If your GPU can't handle large-v3

Drop the model size while developing — same server, same API, just faster/less accurate:

```bash
set WHISPER_MODEL=medium
uvicorn app:app --host 0.0.0.0 --port 8000
```

Swap back to `large-v3` later; nothing else about the integration changes.
