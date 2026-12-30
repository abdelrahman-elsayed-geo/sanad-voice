"""سند voice — text in, Arabic audio out.

One HTTP endpoint, no state, no model on the device:

    POST /api/speak   {"text": "...", "voice": "ar-EG-ShakirNeural"}
      -> {"audio": "<base64 mp3>", "mime": "audio/mpeg", "duration": 10.8,
          "words": [{"w": "...", "start": 0.12, "end": 0.44}, ...],
          "engine": "edge", "voice": "ar-EG-ShakirNeural", "fell_back": false, "ms": 690}

    GET  /api/speak   -> health, and a cheap way for the app to wake the function

PROVIDERS is an ordered list. The first one that answers wins; if all of them fail the endpoint
answers 503 and the app reads with the voice it already has on the device, and says so. Adding a
model we host ourselves later means adding one entry here, not changing the app.
"""
from __future__ import annotations

import asyncio
import base64
import json
import re
import time
import traceback
from fastapi import FastAPI, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse

import edge_tts

MAX_CHARS = 1200

app = FastAPI(docs_url=None, redoc_url=None)
app.add_middleware(CORSMiddleware, allow_origins=["*"], allow_methods=["GET", "POST", "OPTIONS"],
                   allow_headers=["*"], max_age=86400)

EDGE_VOICES = ["ar-EG-ShakirNeural", "ar-EG-SalmaNeural", "ar-SA-HamedNeural", "ar-SA-ZariyahNeural"]
DEFAULT_VOICE = "ar-EG-ShakirNeural"

CORS = {
    "Access-Control-Allow-Origin": "*",
    "Access-Control-Allow-Methods": "GET, POST, OPTIONS",
    "Access-Control-Allow-Headers": "Content-Type",
    "Access-Control-Max-Age": "86400",
}

# Characters a synthesiser would otherwise skip or mis-say.
_FIXES = [
    ("\uFDFA", " صلى الله عليه وسلم "),          # ﷺ
    ("\uFDFB", " جل جلاله "),                    # ﷻ
    ("\u0610", ""), ("\u0611", ""), ("\u0612", ""), ("\u0613", ""),
    ("\u0640", ""),                              # tatweel
    ("\u200f", ""), ("\u200e", ""), ("\ufeff", ""),
]


def prepare(text: str) -> str:
    """Only what the synthesiser cannot say. The words themselves are never changed."""
    t = str(text or "")
    for a, b in _FIXES:
        t = t.replace(a, b)
    t = re.sub(r"[⦗⦘]\s*[0-9٠-٩]{1,4}\s*[⦗⦘]", " ", t)      # page markers
    t = re.sub(r"\(\s*[0-9٠-٩]{1,4}\s*[-–،,]\s*[0-9٠-٩]{1,4}\s*\)", " ", t)  # editor brackets
    t = re.sub(r"[ \t]+", " ", t).strip()
    return t[:MAX_CHARS]


# ------------------------------------------------------------------ providers ----
def edge_synth(text: str, voice: str):
    """Microsoft's neural voices, through the socket their Edge browser reads with."""

    async def run():
        c = edge_tts.Communicate(text, voice, boundary="WordBoundary")
        audio = bytearray()
        words = []
        async for ch in c.stream():
            if ch["type"] == "audio":
                audio += ch["data"]
            elif ch["type"] == "WordBoundary":
                st = ch["offset"] / 1e7
                words.append({"w": ch["text"], "start": round(st, 3), "end": round(st + ch["duration"] / 1e7, 3)})
        return bytes(audio), words

    audio, words = asyncio.run(run())
    if not audio:
        raise RuntimeError("edge returned no audio")
    dur = words[-1]["end"] if words else 0.0
    return {"audio": audio, "words": words, "duration": dur, "engine": "edge", "voice": voice}


PROVIDERS = [edge_synth]


def speak(text: str, voice: str) -> dict:
    errors = []
    for provider in PROVIDERS:
        try:
            out = provider(text, voice)
            out["fell_back"] = bool(errors)
            out["errors"] = errors
            return out
        except Exception as e:                                   # a provider we can lose
            errors.append(f"{provider.__name__}: {type(e).__name__}: {str(e)[:160]}")
    raise RuntimeError("; ".join(errors) or "no provider")




@app.get("/api/speak")
@app.get("/api/health")
def health():
    return {"ok": True, "service": "سند voice", "providers": [p.__name__ for p in PROVIDERS],
            "voices": EDGE_VOICES, "default_voice": DEFAULT_VOICE}


@app.post("/api/speak")
async def speak_endpoint(request: Request):
    t0 = time.time()
    try:
        req = await request.json()
    except Exception:
        return JSONResponse({"error": "bad json"}, status_code=400)

    text = prepare(req.get("text"))
    voice = req.get("voice") or DEFAULT_VOICE
    if voice not in EDGE_VOICES:
        voice = DEFAULT_VOICE
    if not text:
        return JSONResponse({"error": "empty text"}, status_code=400)

    try:
        out = await asyncio.get_running_loop().run_in_executor(None, speak, text, voice)
    except Exception as e:
        traceback.print_exc()
        return JSONResponse({"error": str(e)[:300], "fell_back": True, "engine": "none"}, status_code=503)

    return {
        "audio": base64.b64encode(out["audio"]).decode("ascii"),
        "mime": "audio/mpeg",
        "duration": round(float(out["duration"]), 3),
        "words": out["words"],
        "engine": out["engine"],
        "voice": out["voice"],
        "fell_back": out["fell_back"],
        "ms": int((time.time() - t0) * 1000),
        "bytes": len(out["audio"]),
    }


@app.get("/")
def root():
    return {"service": "سند voice", "see": "/api/speak"}
