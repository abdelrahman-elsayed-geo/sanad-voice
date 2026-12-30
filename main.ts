// سند voice — text in, Arabic audio out.
//
//   POST /api/speak  {text, voice} -> {audio: base64 mp3, duration, words:[{w,start,end}], engine, voice, fell_back, ms}
//   GET  /api/speak  -> health, and a cheap way for the app to wake the service
//
// PROVIDERS is an ordered list; the first that answers wins, a failing one is skipped and the next is
// tried. Adding a voice we host ourselves later is one more entry here, not a change to the app.
import { EdgeTTS } from "npm:@andresaya/edge-tts@1.9.2";

const VOICES = ["ar-EG-ShakirNeural", "ar-EG-SalmaNeural", "ar-SA-HamedNeural", "ar-SA-ZariyahNeural"];
const DEFAULT_VOICE = "ar-EG-ShakirNeural";
const MAX_CHARS = 1200;

const CORS = {
  "access-control-allow-origin": "*",
  "access-control-allow-methods": "GET, POST, OPTIONS",
  "access-control-allow-headers": "content-type",
  "access-control-max-age": "86400",
};

const json = (obj: unknown, status = 200) =>
  new Response(JSON.stringify(obj), {
    status,
    headers: { "content-type": "application/json; charset=utf-8", ...CORS },
  });

// Only what a synthesiser cannot say. The words themselves are never changed.
function prepare(text: string): string {
  let t = String(text || "");
  t = t.replace(/\uFDFA/g, " صلى الله عليه وسلم ")
       .replace(/\uFDFB/g, " جل جلاله ")
       .replace(/[\u0610-\u0613\u0640\u200f\u200e\ufeff]/g, "")
       .replace(/[⦗⦘]\s*[0-9٠-٩]{1,4}\s*[⦗⦘]/g, " ")
       .replace(/\(\s*[0-9٠-٩]{1,4}\s*[-–،,]\s*[0-9٠-٩]{1,4}\s*\)/g, " ")
       .replace(/[ \t]+/g, " ")
       .trim();
  return t.slice(0, MAX_CHARS);
}

type Synth = { audio: Uint8Array; words: { w: string; start: number; end: number }[]; duration: number; engine: string; voice: string };

async function edgeSynth(text: string, voice: string): Promise<Synth> {
  const tts = new EdgeTTS();
  const r = await tts.generate(text, voice, { outputFormat: "audio-24khz-48kbitrate-mono-mp3" });
  const audio = r.audio instanceof Uint8Array ? r.audio : new Uint8Array(r.audio);
  if (!audio.length) throw new Error("edge returned no audio");
  const words = (r.wordBoundaries || []).map((w: any) => ({
    w: w.text,
    start: +(w.offset / 1e7).toFixed(3),
    end: +((w.offset + w.duration) / 1e7).toFixed(3),
  }));
  return { audio, words, duration: words.length ? words[words.length - 1].end : 0, engine: "edge", voice };
}

const PROVIDERS: ((text: string, voice: string) => Promise<Synth>)[] = [edgeSynth];

async function speak(text: string, voice: string): Promise<Synth & { fell_back: boolean }> {
  const errors: string[] = [];
  for (const provider of PROVIDERS) {
    try {
      const out = await provider(text, voice);
      return { ...out, fell_back: errors.length > 0 };
    } catch (e) {
      errors.push(`${provider.name}: ${e instanceof Error ? e.message : String(e)}`);
    }
  }
  throw new Error(errors.join("; ") || "no provider");
}

function b64(bytes: Uint8Array): string {
  let s = "";
  for (let i = 0; i < bytes.length; i += 0x8000) {
    s += String.fromCharCode(...bytes.subarray(i, i + 0x8000));
  }
  return btoa(s);
}

Deno.serve(async (req: Request) => {
  const url = new URL(req.url);
  if (req.method === "OPTIONS") return new Response(null, { status: 204, headers: CORS });
  if (req.method === "GET") {
    return json({
      ok: true, service: "سند voice", providers: PROVIDERS.map((p) => p.name),
      voices: VOICES, default_voice: DEFAULT_VOICE, path: url.pathname,
    });
  }
  if (req.method !== "POST") return json({ error: "method not allowed" }, 405);

  const t0 = Date.now();
  let body: any = {};
  try { body = await req.json(); } catch { return json({ error: "bad json" }, 400); }

  const text = prepare(body.text);
  let voice = body.voice || DEFAULT_VOICE;
  if (!VOICES.includes(voice)) voice = DEFAULT_VOICE;
  if (!text) return json({ error: "empty text" }, 400);

  try {
    const out = await speak(text, voice);
    return json({
      audio: b64(out.audio),
      mime: "audio/mpeg",
      duration: +Number(out.duration).toFixed(3),
      words: out.words,
      engine: out.engine,
      voice: out.voice,
      fell_back: out.fell_back,
      ms: Date.now() - t0,
      bytes: out.audio.length,
    });
  } catch (e) {
    return json({ error: (e instanceof Error ? e.message : String(e)).slice(0, 300), fell_back: true, engine: "none" }, 503);
  }
});
