PROJECT: Grandma's Voicemail — Sarvam Year-End Hackathon (Track: Call Family More)
Goal: a working web app with three features:
  (1) Ambient Call Prompts — a small simulated feed of real-life moments that
      pre-fill a message.
  (2) Async Code-Switched Relay — turns an English/Hinglish voice note into a
      warm, translated voice message in a family member's Indian language, plus
      a one-tap reply hook.
  (3) Warmth Ledger — depth-over-count relationship tracking, no guilt streaks.

ENVIRONMENT
- Interpreter: C:\Users\justyn\py313\python.exe
- Project dir: C:\Users\justyn\sarvam-test
- SDK: sarvamai (already installed). Read the key from .env only.
- Always call python by full path. Never print, log, or commit the API key.
- .env must be in .gitignore. This repo will be PUBLIC, so verify it before any commit.

SECURITY RULES (non-negotiable)
- Load key via python-dotenv; never hardcode.
- .gitignore contains: .env, __pycache__/, *.wav, *.mp3, node_modules/ (if any)
- Never echo the key or write it into logs/output.

STACK
- Backend: Python + FastAPI, serving JSON + static files.
- Frontend: single-page HTML/CSS/JS (no framework) for speed.
- Storage: local SQLite or JSON file for ledger/history. No external DB.
- Audio: store temp files, delete after processing.

PHASE 1 — SCAFFOLD (Day 1 morning)
Create:
- app.py (FastAPI app + routes)
- sarvam_pipeline.py (all Sarvam API calls)
- templates/index.html, static/app.js, static/style.css
- data/ledger.json (Warmth Ledger store)
- requirements.txt (fastapi, uvicorn, sarvamai, python-dotenv, python-multipart)
- .env (blank), .gitignore
Routes: GET "/" (UI), POST "/api/relay" (process voice note), POST "/api/reply" (reply hook), GET "/api/ledger".

PHASE 2 — CORE RELAY (Day 1 afternoon – Day 2)
This is the product. Pipeline in sarvam_pipeline.py:
1. Speech-to-text: Saaras v4, mode="codemix", language_code matching the speaker
   (default "hi-IN" for Hinglish, or "en-IN"). Returns transcript.
   - VERIFY exact SDK signature in https://docs.sarvam.ai/api-reference
   - NOTE: synchronous STT handles ~30s per request. A 45s note must be split
     into <=30s chunks and concatenated. Implement chunking.
2. Translation: Mayura text-translation endpoint, translate transcript from
   source language to the recipient's target Indian language. Preserve names,
   culturally grounded phrasing. Check docs for the exact translate method/model id.
3. Text-to-speech: Bulbul v4 Flash, target_language_code = recipient language.
   Return an audio file the frontend can play.
Return JSON: {transcript, translated_text, audio_url, target_language}.
The whole thing must work end to end with a real recorded sample before adding anything else.

PHASE 3 — EXPRESSIVE VOICE (Day 2, the wow factor)
- Add Instant Voice Cloning: POST /voices/create with a short reference clip,
  then /voices/clone with the voice_id to speak the translated text in the
  user's own voice. (docs: https://docs.sarvam.ai/api-reference)
- Make it optional/toggleable so a failure here doesn't break the base relay.
- If cloning is flaky, fall back to a warm default Bulbul voice. Never block submission on it.

PHASE 4 — REPLY HOOK + WARMTH LEDGER (Day 3)
- Reply hook: recipient taps one of 2 preset answers; store it; show sender the reply.
  Keep it buttons, NOT live audio.
- Warmth Ledger: track interactions in data/ledger.json. Show depth signals
  (follow-up asked? reply received?) over raw counts. Simple visual, no "guilt streak."
- Escalation nudge: track exchange count per contact; after 3+ relays with the same person, surface a "Want to call them?" prompt. The Warmth Ledger records last_live_call so it measures real calls, not messages.

PHASE 5 — FEATURE 1 (Day 4, lightweight)
- "Call prompts" as a small hardcoded/simulated feed of moments (book, receipt,
  workout PR). Each prompt pre-fills a relay message. No external integrations.

PHASE 6 — POLISH + DEMO (Day 5)
- Clean UI copy around warmth-not-guilt. Record a 2–3 min demo with a real
  Hinglish->Hindi (or other Indian language) example.
- Write README: what it does, Sarvam APIs used, how to run, screenshots.
- Ensure the app runs from a clean start with `python app.py`.

COLLABORATION RULES
- After EACH phase: run the app, report what works, paste errors verbatim.
- Ask me before adding any dependency or changing stack.
- Commit to the public repo at least once per working day (leaderboard streak).
- Never commit .env. Verify .gitignore each commit.
- Keep scope tight. If a feature risks the deadline, flag it instead of silently expanding.