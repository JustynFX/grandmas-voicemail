# Grandma's Voicemail

*Speak like you. Sound like home.*

Live app: **https://grandmas-voicemail-production-501ad3ef.up.railway.app/**
Demo video: **https://x.com/Justyn_FX/status/2137974926208532848?AN=p0JSNcLSD6ItYuQr46g&s=20**

![Grandma's Voicemail logo](static/logo.png)

Built for the Sarvam Year-End Hackathon ("Call Family More" track). Record a voice note in English or Hinglish, and the app transcribes it, translates it into your family member's language, and plays it back in a shareable link—without guilt streaks or blank-page pressure.

## What it does

- **Voice Note Relay** — Record in the browser (converted to mono WAV client-side) or upload a `.wav` file. It runs through Sarvam's STT → translation → TTS pipeline and gives you a `/share/<id>` link to send.
- **One-Tap Reply** — Recipients get two simple reply buttons (`I loved hearing this` or `Tell me more`) so they don't have to record anything back.
- **Warmth Ledger** — Tracks real moments (follow-ups asked, replies received, last live call) instead of daily streaks. After 3+ voice notes with someone since your last call, it gently asks: *"Want to call them?"*
- **Conversation Starters** — A shuffleable pair of everyday prompts that pre-fill a thought-starter so you aren't staring at an empty mic button.

## Sarvam AI stack

Everything lives in [`sarvam_pipeline.py`](sarvam_pipeline.py):

- **Saaras (`mode="codemix"`)** — Speech-to-text for English and Hinglish. Clips longer than 30 seconds are chunked and stitched with overlap deduplication.
- **Mayura** — Translates the transcript while keeping names and conversational tone intact.
- **Bulbul (`bulbul:v4-flash` / `bulbul:v3`)** — Generates WAV audio in 11 languages: Hindi, Tamil, Telugu, Kannada, Bengali, Marathi, Gujarati, Malayalam, Punjabi, Odia, and English (`en-IN`), with gender-matched speaker selection.
- **Voice cloning (optional)** — Uses a configured voice ID if enabled, and falls back to the standard Bulbul voice if it fails.

## Stack

- Python, FastAPI, Uvicorn, `sarvamai`, `python-dotenv`, `python-multipart`
- Vanilla HTML/CSS/JS (no build step)
- Local JSON storage (`data/ledger.json`) and generated `.wav` files in `data/`

## Local setup

```bash
pip install -r requirements.txt