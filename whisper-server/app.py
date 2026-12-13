"""
Whisper transcription server for Boses Bantay.

Runs faster-whisper (a CTranslate2 reimplementation of Whisper — noticeably
lighter and faster than the original openai-whisper package) behind a small
FastAPI service. The mobile app POSTs a recorded audio file to /transcribe
and gets back plain text.

Settings below (language=tl, int8_float16, batched inference, beam_size=5,
the Taglish initial prompt, and the barangay-report hotwords) match the
whisper-ctranslate2 CLI run that was verified working on this machine —
same underlying faster-whisper library, just called via the Python API
instead of the CLI so the mobile app can hit it over HTTP.

Run locally on your laptop:
    pip install -r requirements.txt
    uvicorn app:app --host 0.0.0.0 --port 8000

Then find your laptop's LAN IP (ipconfig on Windows -> "IPv4 Address") and
set it in boses-bantay-mobile/.env:
    EXPO_PUBLIC_WHISPER_API_URL=http://<your-laptop-ip>:8000

Your phone and laptop must be on the same Wi-Fi network. If it can't
connect, check Windows Firewall isn't blocking inbound connections on
port 8000 (you'll likely get a prompt the first time you run this — allow
it for Private networks).

To reach this server from anywhere (not just your Wi-Fi), see the
"Connect from anywhere" section in README.md — set WHISPER_API_KEY below
first, then run a Cloudflare Tunnel pointed at this process.
"""

import asyncio
import os
import sys
import tempfile
import traceback

# When faster-whisper runs on GPU, CTranslate2 needs cuBLAS/cuDNN DLLs on the
# search path. Installing the "nvidia-cublas-cu12" / "nvidia-cudnn-cu12" pip
# packages (see requirements.txt / README) drops those DLLs inside the venv's
# site-packages instead of requiring a full system-wide CUDA Toolkit install —
# this adds those folders to Windows' DLL search path before torch/ctranslate2
# try to load anything.
if sys.platform == "win32":
    import ctypes
    import glob
    import site

    # Don't guess the exact package layout (it's changed between nvidia-*-cu12
    # releases) — just walk every site-packages dir this venv can see, find
    # any nvidia\*\bin folder that actually contains DLLs, and register all
    # of them. Cheap (runs once at startup) and layout-proof.
    _search_roots = set(site.getsitepackages())
    _venv_site_packages = os.path.join(os.path.dirname(os.path.abspath(__file__)), "venv", "Lib", "site-packages")
    _search_roots.add(_venv_site_packages)

    _added = []
    _loaded = []
    _failed = []
    for _root in _search_roots:
        for _dll_dir in glob.glob(os.path.join(_root, "nvidia", "*", "bin")):
            if not os.path.isdir(_dll_dir):
                continue
            _dlls = glob.glob(os.path.join(_dll_dir, "*.dll"))
            if not _dlls:
                continue
            os.add_dll_directory(_dll_dir)
            _added.append(_dll_dir)
            # os.add_dll_directory only helps Python's own import machinery.
            # CTranslate2's native code loads cublas/cudnn by bare filename
            # (LoadLibrary("cublas64_12.dll")) at first CUDA use, which does
            # NOT consult add_dll_directory-registered paths. Explicitly
            # preloading each DLL by absolute path here puts it in the
            # process's already-loaded-modules table, so when CTranslate2
            # later asks Windows for it by name, Windows finds the copy
            # that's already resident instead of searching the filesystem.
            for _dll_path in _dlls:
                try:
                    ctypes.WinDLL(_dll_path)
                    _loaded.append(os.path.basename(_dll_path))
                except OSError as _exc:
                    _failed.append((os.path.basename(_dll_path), str(_exc)))

    print(f"[startup] CUDA DLL dirs registered: {_added}")
    print(f"[startup] CUDA DLLs preloaded: {_loaded}")
    if _failed:
        print(f"[startup] WARNING: some CUDA DLLs failed to preload: {_failed}")
    if not _loaded:
        print("[startup] WARNING: no nvidia-*-cu12 DLLs found/loaded — GPU transcription will likely fail with a missing cublas/cudnn DLL error.")

from fastapi import Depends, FastAPI, File, Form, Header, HTTPException, UploadFile
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse
from pydantic import BaseModel
from faster_whisper import WhisperModel, BatchedInferencePipeline

import llm
from extraction import extract as run_extraction
from summarize import summarize as run_summarize

MODEL_SIZE = os.environ.get("WHISPER_MODEL", "large-v3")
DEVICE = os.environ.get("WHISPER_DEVICE", "cuda")
# int8_float16 is what actually ran on this GPU in the verified CLI test —
# lighter than plain float16, worth keeping as the default here rather
# than reverting to a heavier setting that might not fit in VRAM.
COMPUTE_TYPE = os.environ.get("WHISPER_COMPUTE_TYPE", "int8_float16")

# Reports are expected in Filipino/Taglish — locking language to "tl"
# instead of auto-detecting skips the detection step and avoids Whisper
# occasionally mis-guessing the language on short or noisy clips.
LANGUAGE = os.environ.get("WHISPER_LANGUAGE", "tl")
BEAM_SIZE = int(os.environ.get("WHISPER_BEAM_SIZE", "5"))
BATCH_SIZE = int(os.environ.get("WHISPER_BATCH_SIZE", "8"))

# Nudges Whisper's decoding toward the vocabulary and code-switching
# pattern actual reports use — verified to noticeably help with barangay-
# specific terms in the CLI test.
INITIAL_PROMPT = os.environ.get(
    "WHISPER_INITIAL_PROMPT",
    "Ito ay isang Taglish na usapan, halo ng Tagalog at English.",
)
HOTWORDS = os.environ.get(
    "WHISPER_HOTWORDS",
    "barangay,purok,kagawad,tanod,reklamo,nagkaroke,inuman,kapitbahay,residente,nakatulog,aksyon",
)

# Per-question decoding tuning for the guided report flow.
#
# The mobile app sends a "field" alongside the audio telling us which of the
# 7 interview questions this clip answers. Each answer type has a very
# different vocabulary, and a single generic prompt does worst on exactly the
# short, high-value answers the blotter needs correct — names and times.
# Priming Whisper per field measurably reduces garbled names, wrong dates,
# and mangled street/landmark references.
#
# Falls back to the generic INITIAL_PROMPT/HOTWORDS above when no field is
# sent, so the plain /transcribe contract still works unchanged.
FIELD_TUNING: dict[str, dict[str, str]] = {
    "reporter": {
        "prompt": "Ang tagapag-report ay nagsasabi ng kanyang buong pangalan at address o purok.",
        "hotwords": "purok,barangay,kalye,street,blok,block,lote,lot,sitio,phase,subdivision,Juan,Maria,Jose,dela,Cruz,Santos,Reyes,Bautista,Garcia,Mendoza",
    },
    "incidentAt": {
        "prompt": "Ang tagapag-report ay nagsasabi ng petsa at oras ng insidente, halimbawa: kagabi mga alas-onse ng gabi, o noong Lunes ng umaga.",
        "hotwords": "kagabi,kahapon,kaninang,umaga,tanghali,hapon,gabi,madaling araw,alas,alas-una,alas-dos,alas-otso,alas-nuwebe,alas-diyes,alas-onse,alas-dose,Lunes,Martes,Miyerkules,Huwebes,Biyernes,Sabado,Linggo,Enero,Pebrero,Marso,Abril,Mayo,Hunyo,Hulyo,Agosto,Setyembre,Oktubre,Nobyembre,Disyembre",
    },
    "location": {
        "prompt": "Ang tagapag-report ay nagsasabi kung saan eksakto nangyari ang insidente, kasama ang mga landmark.",
        "hotwords": "purok,kanto,tapat,tabi,harap,likod,malapit,basketball court,barangay hall,talipapa,palengke,sari-sari store,eskinita,kalsada,kalye,daan,ilaw,poste,tulay,simbahan,eskuwelahan",
    },
    "otherParties": {
        "prompt": "Ang tagapag-report ay nagbibigay ng pangalan ng mga kasangkot sa insidente.",
        "hotwords": "kapitbahay,kaibigan,kamag-anak,asawa,anak,ama,ina,kuya,ate,Mang,Aling,ginoo,ginang,hindi ko kilala,hindi po kilala,Juan,Maria,Jose,dela,Cruz,Santos,Reyes",
    },
    "description": {
        # The narrative answer — keep the original verified tuning, this is
        # the field the CLI test was tuned against.
        "prompt": INITIAL_PROMPT,
        "hotwords": HOTWORDS,
    },
    "witnesses": {
        "prompt": "Ang tagapag-report ay nagsasabi kung may mga saksi sa insidente at sino sila.",
        "hotwords": "saksi,nakakita,nakasaksi,kapitbahay,walang saksi,wala po,marami,dalawa,tatlo,Mang,Aling,tanod,Juan,Maria,Jose,dela,Cruz,Santos",
    },
    "evidence": {
        "prompt": "Ang tagapag-report ay nagsasabi kung may larawan, video, o iba pang ebidensya.",
        "hotwords": "larawan,litrato,picture,photo,video,recording,resibo,dokumento,medical certificate,screenshot,mensahe,text,chat,wala po,meron po,CCTV",
    },
}

# Set once this server is reachable from the open internet (via the tunnel
# below) instead of just your home Wi-Fi — unset/empty means no auth, which
# is fine for local-only dev but not once a public URL exists. The mobile
# app sends this back as the X-API-Key header (see transcribe.ts).
API_KEY = os.environ.get("WHISPER_API_KEY")

# Printed at startup, not just documented — "is the key actually what I
# think it is" turned out to need a real answer more than once (typos in a
# `set` command, a stale terminal, forgetting which window has it set).
# Masked to first/last 3 characters so this is safe to leave on even if
# someone screen-shares the terminal.
if API_KEY:
    _masked = API_KEY[:3] + "…" + API_KEY[-3:] if len(API_KEY) > 6 else "***"
    print(f"[startup] WHISPER_API_KEY is set: {_masked} (length {len(API_KEY)}) — auth required on /transcribe.")
else:
    print("[startup] WHISPER_API_KEY is NOT set — /transcribe has NO auth. Fine for local-only testing, not once tunneled.")


def _require_api_key(x_api_key: str | None = Header(default=None, alias="X-API-Key")):
    if API_KEY and x_api_key != API_KEY:
        raise HTTPException(status_code=401, detail="Missing or invalid API key")


print(f"Loading Whisper model '{MODEL_SIZE}' on {DEVICE} ({COMPUTE_TYPE})... this can take a while the first time (downloads the model).")
_model = WhisperModel(MODEL_SIZE, device=DEVICE, compute_type=COMPUTE_TYPE)
# BatchedInferencePipeline is what --batched True / --batch_size 8 map to
# on the CLI — splits audio into batched chunks for faster GPU throughput.
model = BatchedInferencePipeline(model=_model)
print("Model loaded. Ready.")

app = FastAPI(title="Boses Bantay Whisper Server")

# CORS doesn't actually protect anything here — React Native's fetch isn't a
# browser, so the CORS check never runs against it. WHISPER_API_KEY above is
# the real gate once this is reachable publicly; this stays wide open
# because tightening it would give a false sense of security, not real
# security.
app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_methods=["*"],
    allow_headers=["*"],
)


@app.get("/health")
def health():
    return {
        "status": "ok",
        "model": MODEL_SIZE,
        "device": DEVICE,
        "language": LANGUAGE,
        # Reported separately from Whisper's status because they fail
        # independently: the app is fully usable with the LLM down (it falls
        # back to plain per-chunk recordings), so "is Ollama up" is
        # diagnostic information, not a readiness gate.
        "llm": {
            "available": llm.is_configured(),
            "model": llm.OLLAMA_MODEL,
        },
    }


# ── LLM endpoints ────────────────────────────────────────────────────────
#
# Both of these return an empty/null result instead of an error status when
# the model is unavailable. That's deliberate and load-bearing: the mobile
# app treats "extractor found nothing" and "extractor is down" identically,
# falling back to a normal recording prompt, and a filing must never fail
# because a summarization model was offline. See llm.LlmUnavailable.


class ExtractRequest(BaseModel):
    transcript: str
    chunk: str


@app.post("/extract")
def extract_endpoint(req: ExtractRequest, _auth: None = Depends(_require_api_key)):
    if not req.transcript.strip():
        return {}
    try:
        result = run_extraction(req.transcript, req.chunk)
        found = [k for k, v in result.items() if v]
        print(f"[extract] chunk={req.chunk} found={found or '-'}")
        return result
    except llm.LlmUnavailable as exc:
        print(f"[extract] unavailable: {exc}")
        return {}
    except Exception as exc:
        traceback.print_exc()
        print(f"[extract] failed: {exc}")
        return {}


class SummarizeRequest(BaseModel):
    narrative: str
    structured: dict = {}


@app.post("/summarize")
def summarize_endpoint(req: SummarizeRequest, _auth: None = Depends(_require_api_key)):
    if not req.narrative.strip():
        return JSONResponse(status_code=200, content=None)
    try:
        brief = run_summarize(req.narrative, req.structured or {})
        print(f"[summarize] {brief['text'][:70]!r}")
        return brief
    except llm.LlmUnavailable as exc:
        print(f"[summarize] unavailable: {exc}")
        return JSONResponse(status_code=200, content=None)
    except Exception as exc:
        traceback.print_exc()
        print(f"[summarize] failed: {exc}")
        return JSONResponse(status_code=200, content=None)


def _run_transcription(tmp_path: str, field: str | None = None) -> dict:
    """Blocking, CPU/GPU-bound work — called via asyncio.to_thread so it
    doesn't freeze the event loop. Without this, a long recording (which can
    take well over a minute to transcribe) blocks uvicorn from doing
    anything else on that worker for the whole duration, including replying
    to the client — which is what was causing long recordings to appear to
    hang or die with no response."""
    tuning = FIELD_TUNING.get(field or "", {})
    prompt = tuning.get("prompt", INITIAL_PROMPT)
    hotwords = tuning.get("hotwords", HOTWORDS)

    # vad_filter trims silence, which both speeds things up and stops
    # Whisper from hallucinating text over dead air — common with
    # phone recordings that have a beat of silence before/after speech.
    segments, info = model.transcribe(
        tmp_path,
        language=LANGUAGE,
        vad_filter=True,
        beam_size=BEAM_SIZE,
        batch_size=BATCH_SIZE,
        initial_prompt=prompt,
        hotwords=hotwords,
    )
    text = " ".join(segment.text.strip() for segment in segments).strip()
    return {
        "text": text,
        "field": field,
        "language": info.language,
        "language_probability": info.language_probability,
        "duration": info.duration,
    }


@app.post("/transcribe")
async def transcribe(
    file: UploadFile = File(...),
    field: str | None = Form(default=None),
    _auth: None = Depends(_require_api_key),
):
    suffix = os.path.splitext(file.filename or "audio.m4a")[1] or ".m4a"
    with tempfile.NamedTemporaryFile(delete=False, suffix=suffix) as tmp:
        tmp.write(await file.read())
        tmp_path = tmp.name

    try:
        result = await asyncio.to_thread(_run_transcription, tmp_path, field)
        print(f"[transcribe] field={field or '-'} duration={result['duration']:.1f}s -> {result['text'][:60]!r}")
        return result
    except Exception as exc:
        # Log the full traceback server-side, but also send a real error
        # body back instead of letting FastAPI's default handler return a
        # bare 500 with nothing readable — that's why the app was showing
        # "throws an error, no output" with no useful message.
        traceback.print_exc()
        return JSONResponse(
            status_code=500,
            content={"error": str(exc) or exc.__class__.__name__},
        )
    finally:
        os.unlink(tmp_path)


# Barangay-Bot uses the existing Supabase vector database through its RPC.
import chat as barangay_chat
from pydantic import Field


class ChatTurn(BaseModel):
    role: str = Field(pattern="^(user|assistant)$")
    content: str = Field(min_length=1, max_length=1200)


class ChatRequest(BaseModel):
    query: str = Field(min_length=1, max_length=4000)
    history: list[ChatTurn] = Field(default_factory=list, max_length=6)


@app.post("/api/chat")
def chat_endpoint(req: ChatRequest, _auth: None = Depends(_require_api_key)):
    query = req.query.strip()
    if not query:
        raise HTTPException(status_code=422, detail="Query cannot be blank")
    try:
        result = barangay_chat.answer_query(query, [turn.model_dump() for turn in req.history])
        return JSONResponse(status_code=503 if result.get("status") == "service_failure" else 200, content=result)
    except barangay_chat.ChatUnavailable as exc:
        print(f"[chat] {exc}")
        raise HTTPException(status_code=503, detail="Barangay-Bot is temporarily unavailable") from exc
