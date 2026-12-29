# Grandma's Voicemail

*Speak like you. Sound like home.*

Built for the **Sarvam Year-End Hackathon — "Call Family More" Track**, Grandma's Voicemail helps you send warm voice notes across Indian languages without turning family connection into a guilt streak.

![Grandma's Voicemail logo](static/logo.png)

## What It Does

1. **Voice Note Relay**
   Record directly in the browser (converted to mono WAV client-side) or upload a `.wav` file in English or Hinglish. Grandma's Voicemail transcribes, translates, and speaks your message warmly in your family member's language, then generates a shareable `/share/<id>` recipient view.
2. **One-Tap Reply & Warmth Ledger**
   Recipients reply with one of two gentle buttons (`I loved hearing this` or `Tell me more`)—no recording required. The Warmth Ledger tracks depth signals (follow-ups asked, replies received, and `last_live_call`) instead of raw counts or streaks. After **3+ relays** with the same person since your last live call, it surfaces a quiet nudge: *"Want to call them?"*
3. **Ambient Conversation Starters**
   A lightweight, shuffleable feed of everyday moments (a book, a receipt, a workout PR, and more) that pre-fills a thought-starter and flags a follow-up question.

## Sarvam AI Stack

All API calls live in [`sarvam_pipeline.py`](sarvam_pipeline.py):

- **Speech-to-Text (`saaras`)** — `mode="codemix"` for English/Hinglish code-switching. Audio longer than 30 seconds is automatically chunked and stitched with overlap deduplication.
- **Translation (`mayura`)** — Translates the transcript into the recipient's target Indian language while preserving names and conversational warmth.
- **Text-to-Speech (`bulbul:v4-flash` / `bulbul:v3`)** — Synthesizes natural WAV speech across **11 supported languages**: Hindi (`hi-IN`), Tamil (`ta-IN`), Telugu (`te-IN`), Kannada (`kn-IN`), Bengali (`bn-IN`), Marathi (`mr-IN`), Gujarati (`gu-IN`), Malayalam (`ml-IN`), Punjabi (`pa-IN`), Odia (`od-IN`), and English (`en-IN`), with gender-matched speaker selection.
- **Instant Voice Cloning (optional)** — When enabled and configured with a gender-matched active voice ID, synthesizes in your cloned voice and safely falls back to the standard Bulbul voice if cloning is unavailable or fails.

## Tech Stack

- **Backend:** Python, FastAPI, Uvicorn, `sarvamai`, `python-dotenv`, `python-multipart`
- **Frontend:** Vanilla HTML, CSS, and JavaScript (no build step or framework)
- **Storage:** Local JSON (`data/ledger.json`) + generated WAV files in `data/`

## Local Setup

1. **Install dependencies**
   ```bash
   pip install -r requirements.txt
   ```
2. **Configure environment**
   Create a `.env` file in the project root (already ignored by `.gitignore`):
   ```env
   SARVAM_API_KEY=your_sarvam_api_key_here
   ```
3. **Run the app**
   ```bash
   python app.py
   ```
   The server binds to `0.0.0.0:$PORT` (default `8000`). Open <http://localhost:8000>.

## Running Tests

```bash
python -m unittest discover -s tests -v
node tests/test_frontend_helpers.js
```

## API Routes

| Route | Method | Description |
| --- | --- | --- |
| `/` | `GET` | Main web UI |
| `/health` | `GET` | Health check (`{"status": "ok"}`) |
| `/favicon.ico` | `GET` | Multi-size brand favicon |
| `/api/relay` | `POST` | Runs STT → Translate → TTS, records relay in ledger, returns audio & share URL |
| `/api/audio/{filename}` | `GET` | Serves generated `.wav` relay audio |
| `/share/{interaction_id}` | `GET` | Recipient playback + one-tap reply page |
| `/api/reply` | `POST` | Records a preset reply for an interaction |
| `/api/ledger` | `GET` | Returns contacts, warmth signals, and recent entries |
| `/api/live-call` | `POST` | Logs a real live call and resets the escalation nudge counter |

## Deploying on Render

See [`RENDER_DEPLOYMENT.md`](RENDER_DEPLOYMENT.md) for deployment notes. Start command:

```text
python app.py
```

Set `SARVAM_API_KEY` in the Render dashboard environment settings (never commit `.env`).

### Render Free-Tier Caveats

- **15-minute spin-down:** Free web services sleep after 15 minutes of inactivity, so the first request after idle time may take 30–60 seconds to wake up.
- **Ephemeral disk:** Redeploys and restarts reset the local filesystem. `data/ledger.json`, generated `.wav` audio files, and existing `/share/<id>` links will not persist across resets unless a persistent disk is attached and storage paths are pointed to it.

## Security

- API keys are loaded via `python-dotenv` from `.env` or environment variables—never hardcoded or logged.
- `.gitignore` excludes `.env`, `__pycache__/`, `*.wav`, `*.mp3`, `node_modules/`, and `data/run_*.json`.
