# سند voice

Text in, Arabic audio out, for the سند hadith reader.

`POST /api/speak` with `{"text": "...", "voice": "ar-EG-ShakirNeural"}` returns the mp3 as base64
plus per-word timings. `GET /api/speak` is a health check. CORS is open to any origin.
