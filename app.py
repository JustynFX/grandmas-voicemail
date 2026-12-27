import json
import os
from pathlib import Path

from fastapi import FastAPI, File, Form, HTTPException, UploadFile
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field

from sarvam_pipeline import (
    RelayProcessingError,
    normalize_speaker_gender,
    run_relay,
)


PROJECT_DIR = Path(__file__).resolve().parent
STATIC_DIR = PROJECT_DIR / "static"
TEMPLATES_DIR = PROJECT_DIR / "templates"
LEDGER_PATH = PROJECT_DIR / "data" / "ledger.json"
RUNS_DIR = PROJECT_DIR / "data"

app = FastAPI(title="Grandma's Voicemail")
app.mount("/static", StaticFiles(directory=STATIC_DIR), name="static")


def get_bind_port() -> int:
    raw_port = os.getenv("PORT", "8000")
    try:
        port = int(raw_port)
    except ValueError:
        return 8000
    return port if 1 <= port <= 65535 else 8000


class ReplyRequest(BaseModel):
    interaction_id: str = Field(min_length=1)
    reply: str = Field(min_length=1)


@app.get("/")
async def home() -> FileResponse:
    return FileResponse(TEMPLATES_DIR / "index.html")


@app.get("/favicon.ico")
async def favicon() -> FileResponse:
    favicon_path = STATIC_DIR / "favicon.ico"
    if not favicon_path.is_file():
        raise HTTPException(status_code=404, detail="Favicon not found.")
    return FileResponse(favicon_path, media_type="image/x-icon")


@app.get("/health")
async def health() -> dict[str, str]:
    return {"status": "ok"}


@app.get("/share/{interaction_id}")
async def share(interaction_id: str) -> FileResponse:
    return FileResponse(TEMPLATES_DIR / "share.html")


@app.post("/api/relay")
def relay(
    voice_note: UploadFile = File(...),
    source_language: str = Form("hi-IN"),
    target_language: str = Form(...),
    speaker_gender: str | None = Form(default=None),
) -> dict[str, str]:
    try:
        normalized_gender = normalize_speaker_gender(speaker_gender)
        result = run_relay(
            voice_note.file.read(),
            input_filename=voice_note.filename or "voice-note.wav",
            source_language=source_language,
            target_language=target_language,
            speaker_gender=normalized_gender,
        )
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    except RelayProcessingError as exc:
        raise HTTPException(status_code=502, detail=str(exc)) from exc
    return result


@app.get("/api/audio/{filename}")
def get_audio(filename: str) -> FileResponse:
    if Path(filename).name != filename or not filename.startswith("run_") or not filename.endswith(".wav"):
        raise HTTPException(status_code=404, detail="Audio file not found.")
    audio_path = RUNS_DIR / filename
    if not audio_path.is_file():
        raise HTTPException(status_code=404, detail="Audio file not found.")
    return FileResponse(audio_path, media_type="audio/wav")


@app.post("/api/reply")
async def reply(request: ReplyRequest) -> dict[str, str]:
    raise HTTPException(
        status_code=501,
        detail="Reply handling will be added in Phase 4.",
    )


@app.get("/api/ledger")
async def get_ledger() -> dict:
    with LEDGER_PATH.open(encoding="utf-8") as ledger_file:
        return json.load(ledger_file)


if __name__ == "__main__":
    import uvicorn

    uvicorn.run(app, host="0.0.0.0", port=get_bind_port())
