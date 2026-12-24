import json
from pathlib import Path

from fastapi import FastAPI, File, Form, HTTPException, UploadFile
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field


PROJECT_DIR = Path(__file__).resolve().parent
STATIC_DIR = PROJECT_DIR / "static"
TEMPLATES_DIR = PROJECT_DIR / "templates"
LEDGER_PATH = PROJECT_DIR / "data" / "ledger.json"

app = FastAPI(title="Grandma's Voicemail")
app.mount("/static", StaticFiles(directory=STATIC_DIR), name="static")


class ReplyRequest(BaseModel):
    interaction_id: str = Field(min_length=1)
    reply: str = Field(min_length=1)


@app.get("/")
async def home() -> FileResponse:
    return FileResponse(TEMPLATES_DIR / "index.html")


@app.post("/api/relay")
async def relay(
    voice_note: UploadFile = File(...),
    source_language: str = Form("hi-IN"),
    target_language: str = Form(...),
) -> dict[str, str]:
    raise HTTPException(
        status_code=501,
        detail="Voice relay processing will be added in Phase 2.",
    )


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

    uvicorn.run(app, host="127.0.0.1", port=8000)
