import html
import json
import os
import re
import sys
import tempfile
import threading
import traceback
import uuid
from datetime import datetime, timezone
from pathlib import Path
from typing import Literal

from fastapi import FastAPI, File, Form, HTTPException, UploadFile
from fastapi.responses import FileResponse, HTMLResponse, JSONResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field

from sarvam_pipeline import (
    RelayProcessingError,
    normalize_speaker_gender,
    run_relay,
    validate_target_language,
)


PROJECT_DIR = Path(__file__).resolve().parent
STATIC_DIR = PROJECT_DIR / "static"
TEMPLATES_DIR = PROJECT_DIR / "templates"
LEDGER_PATH = PROJECT_DIR / "data" / "ledger.json"
RUNS_DIR = PROJECT_DIR / "data"
LEDGER_LOCK = threading.Lock()
REPLY_OPTIONS = {
    "loved_hearing_this": "I loved hearing this",
    "tell_me_more": "Tell me more",
}
ESCALATION_THRESHOLD = 3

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
    reply: Literal["loved_hearing_this", "tell_me_more"]


class LiveCallRequest(BaseModel):
    contact_id: str = Field(min_length=1)


def _empty_ledger() -> dict:
    return {"version": 1, "contacts": {}, "entries": []}


def _read_ledger() -> dict:
    if not LEDGER_PATH.exists():
        return _empty_ledger()
    with LEDGER_PATH.open(encoding="utf-8") as ledger_file:
        ledger = json.load(ledger_file)
    if not isinstance(ledger, dict):
        raise ValueError("Ledger data must be a JSON object.")
    ledger.setdefault("version", 1)
    ledger.setdefault("contacts", {})
    ledger.setdefault("entries", [])
    if not isinstance(ledger["contacts"], dict) or not isinstance(ledger["entries"], list):
        raise ValueError("Ledger contacts must be an object and entries must be a list.")
    return ledger


def _write_ledger(ledger: dict) -> None:
    LEDGER_PATH.parent.mkdir(parents=True, exist_ok=True)
    temporary_path = None
    try:
        with tempfile.NamedTemporaryFile(
            mode="w",
            encoding="utf-8",
            dir=LEDGER_PATH.parent,
            prefix="ledger-",
            suffix=".tmp",
            delete=False,
        ) as temporary_file:
            temporary_path = Path(temporary_file.name)
            json.dump(ledger, temporary_file, ensure_ascii=False, indent=2)
            temporary_file.write("\n")
        os.replace(temporary_path, LEDGER_PATH)
    except Exception:
        if temporary_path is not None and temporary_path.exists():
            temporary_path.unlink()
        raise


def _timestamp() -> str:
    return datetime.now(timezone.utc).isoformat().replace("+00:00", "Z")


def _contact_id(name: str) -> str:
    return " ".join(name.strip().split()).casefold()


def _validate_contact_selection(contact_id: str | None, contact_name: str) -> None:
    if contact_id is None:
        return
    with LEDGER_LOCK:
        contact = _read_ledger()["contacts"].get(contact_id)
    if contact is None:
        raise ValueError("The selected contact no longer exists.")
    if _contact_id(contact_name) != _contact_id(contact["name"]):
        raise ValueError("The selected contact does not match contact_name.")


def _new_contact(contact_id: str, name: str) -> dict:
    return {
        "id": contact_id,
        "name": name,
        "relay_count": 0,
        "relays_since_live_call": 0,
        "replies_received": 0,
        "follow_ups_asked": 0,
        "follow_ups_received": 0,
        "last_live_call": None,
    }


def _contact_summary(contact: dict) -> dict:
    return {
        **contact,
        "escalation_nudge": (
            contact.get("relays_since_live_call", 0) >= ESCALATION_THRESHOLD
        ),
    }


def _record_relay(
    contact_name: str,
    follow_up_asked: bool,
    prompt_message: str,
    audio_url: str,
    selected_contact_id: str | None = None,
) -> dict:
    normalized_name = " ".join(contact_name.strip().split())
    contact_id = selected_contact_id or _contact_id(normalized_name)
    now = _timestamp()
    interaction_id = uuid.uuid4().hex
    with LEDGER_LOCK:
        ledger = _read_ledger()
        if selected_contact_id is not None:
            existing_contact = ledger["contacts"].get(selected_contact_id)
            if existing_contact is None:
                raise ValueError("The selected contact no longer exists.")
            if _contact_id(normalized_name) != _contact_id(existing_contact["name"]):
                raise ValueError("The selected contact does not match contact_name.")
        contact = ledger["contacts"].setdefault(
            contact_id,
            _new_contact(contact_id, normalized_name),
        )
        contact["relay_count"] = contact.get("relay_count", 0) + 1
        contact["relays_since_live_call"] = (
            contact.get("relays_since_live_call", 0) + 1
        )
        if follow_up_asked:
            contact["follow_ups_asked"] = contact.get("follow_ups_asked", 0) + 1
        entry = {
            "id": interaction_id,
            "contact_id": contact_id,
            "contact_name": contact["name"],
            "created_at": now,
            "summary": prompt_message.strip() or "Voice note sent",
            "audio_url": audio_url,
            "follow_up_asked": follow_up_asked,
            "follow_up_received": False,
            "reply_received": False,
            "reply": None,
            "reply_label": None,
            "reply_received_at": None,
        }
        ledger["entries"].append(entry)
        _write_ledger(ledger)
    return {
        "interaction_id": interaction_id,
        "contact_id": contact_id,
        "contact_name": contact["name"],
        "share_url": f"/share/{interaction_id}",
        "follow_up_asked": follow_up_asked,
        "escalation_nudge": _contact_summary(contact)["escalation_nudge"],
    }


def _record_reply(interaction_id: str, reply_value: str) -> dict:
    with LEDGER_LOCK:
        ledger = _read_ledger()
        entry = next(
            (item for item in ledger["entries"] if item.get("id") == interaction_id),
            None,
        )
        if entry is None:
            raise LookupError("Relay interaction not found.")
        if entry.get("reply_received"):
            raise RuntimeError("A reply has already been recorded for this interaction.")
        contact = ledger["contacts"].get(entry["contact_id"])
        if contact is None:
            raise ValueError("Relay interaction references an unknown contact.")
        now = _timestamp()
        entry["reply"] = reply_value
        entry["reply_label"] = REPLY_OPTIONS[reply_value]
        entry["reply_received"] = True
        entry["reply_received_at"] = now
        contact["replies_received"] = contact.get("replies_received", 0) + 1
        if reply_value == "tell_me_more":
            entry["follow_up_received"] = True
            contact["follow_ups_received"] = contact.get("follow_ups_received", 0) + 1
        _write_ledger(ledger)
    return {
        "interaction_id": interaction_id,
        "contact_id": contact["id"],
        "contact_name": contact["name"],
        "reply": reply_value,
        "reply_label": entry["reply_label"],
        "reply_received_at": now,
        "reply_received": True,
        "follow_up_received": entry["follow_up_received"],
        "replies_received": contact["replies_received"],
        "follow_ups_received": contact["follow_ups_received"],
    }


def _record_live_call(contact_id: str) -> dict:
    with LEDGER_LOCK:
        ledger = _read_ledger()
        contact = ledger["contacts"].get(contact_id)
        if contact is None:
            raise LookupError("Contact not found.")
        contact["last_live_call"] = _timestamp()
        contact["relays_since_live_call"] = 0
        _write_ledger(ledger)
        return _contact_summary(contact)


def _ledger_response() -> dict:
    with LEDGER_LOCK:
        ledger = _read_ledger()
        return {
            **ledger,
            "contacts": [
                _contact_summary(contact)
                for contact in sorted(
                    ledger["contacts"].values(),
                    key=lambda item: item["name"].casefold(),
                )
            ],
        }


def _share_entry(interaction_id: str) -> dict:
    if re.fullmatch(r"[0-9a-f]{32}", interaction_id) is None:
        raise LookupError("Shared relay not found.")
    with LEDGER_LOCK:
        ledger = _read_ledger()
        entry = next(
            (item for item in ledger["entries"] if item.get("id") == interaction_id),
            None,
        )
        if entry is None:
            raise LookupError("Shared relay not found.")
        audio_url = entry.get("audio_url", "")
        if not isinstance(audio_url, str):
            raise LookupError("Shared audio not found.")
        audio_match = re.fullmatch(r"/api/audio/(run_[A-Za-z0-9]+\.wav)", audio_url)
        if audio_match is None or not (RUNS_DIR / audio_match.group(1)).is_file():
            raise LookupError("Shared audio not found.")
        return {
            "id": interaction_id,
            "contact_name": entry["contact_name"],
            "audio_url": audio_url,
            "reply_received": bool(entry.get("reply_received")),
            "reply_label": entry.get("reply_label"),
        }


@app.get("/")
async def home() -> FileResponse:
    return FileResponse(TEMPLATES_DIR / "index.html")


@app.get("/favicon.ico", include_in_schema=False)
async def favicon() -> FileResponse:
    favicon_path = STATIC_DIR / "favicon.ico"
    if not favicon_path.is_file():
        raise HTTPException(status_code=404, detail="Favicon not found.")
    return FileResponse(favicon_path, media_type="image/x-icon")


@app.get("/health")
async def health() -> dict[str, str]:
    return {"status": "ok"}


@app.post("/api/relay", response_model=None)
def relay(
    voice_note: UploadFile = File(...),
    source_language: str = Form("hi-IN"),
    target_language: str = Form(...),
    speaker_gender: str | None = Form(default=None),
    contact_name: str = Form(default="Mom", min_length=1, max_length=80),
    contact_id: str | None = Form(default=None),
    follow_up_asked: bool = Form(default=False),
    prompt_message: str = Form(default="", max_length=320),
) -> dict[str, object] | JSONResponse:
    try:
        normalized_contact_name = " ".join(contact_name.strip().split())
        if not normalized_contact_name:
            raise HTTPException(status_code=422, detail="contact_name cannot be blank.")
        try:
            _validate_contact_selection(contact_id, normalized_contact_name)
        except ValueError as exc:
            raise HTTPException(status_code=422, detail=str(exc)) from exc
        try:
            normalized_gender = normalize_speaker_gender(speaker_gender)
            normalized_target_language = validate_target_language(target_language)
            result = run_relay(
                voice_note.file.read(),
                input_filename=voice_note.filename or "voice-note.wav",
                source_language=source_language,
                target_language=normalized_target_language,
                speaker_gender=normalized_gender,
            )
        except ValueError as exc:
            raise HTTPException(status_code=422, detail=str(exc)) from exc
        except RelayProcessingError as exc:
            raise HTTPException(status_code=502, detail=str(exc)) from exc
        audio_url = result.get("audio_url")
        if not isinstance(audio_url, str):
            raise HTTPException(status_code=502, detail="Relay audio was not produced.")
        result.update(
            _record_relay(
                normalized_contact_name,
                follow_up_asked,
                prompt_message,
                audio_url,
                selected_contact_id=contact_id,
            )
        )
        return result
    except HTTPException:
        raise
    except Exception as exc:
        traceback.print_exc(file=sys.stderr)
        print(f"ERROR in /api/relay: {type(exc).__name__}: {exc}", file=sys.stderr, flush=True)
        return JSONResponse(
            status_code=500,
            content={"error": f"{type(exc).__name__}: {exc}"},
        )


@app.get("/api/audio/{filename}")
def get_audio(filename: str) -> FileResponse:
    if Path(filename).name != filename or not filename.startswith("run_") or not filename.endswith(".wav"):
        raise HTTPException(status_code=404, detail="Audio file not found.")
    audio_path = RUNS_DIR / filename
    if not audio_path.is_file():
        raise HTTPException(status_code=404, detail="Audio file not found.")
    return FileResponse(audio_path, media_type="audio/wav")


@app.get("/share/{interaction_id}", response_class=HTMLResponse)
def share_relay(interaction_id: str) -> HTMLResponse:
    try:
        entry = _share_entry(interaction_id)
    except LookupError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc

    safe_name = html.escape(entry["contact_name"], quote=True)
    safe_audio_url = html.escape(entry["audio_url"], quote=True)
    safe_interaction_id = html.escape(entry["id"], quote=True)
    if entry["reply_received"]:
        reply_content = (
            '<p class="reply-status" id="reply-status">Reply received: '
            f'{html.escape(entry["reply_label"] or "", quote=True)}</p>'
            '<div id="reply-buttons" hidden></div>'
        )
    else:
        reply_content = (
            '<p class="reply-status" id="reply-status" role="status" '
            'aria-live="polite">Send a little reply.</p>'
            f'<div class="reply-buttons" id="reply-buttons" '
            f'data-interaction-id="{safe_interaction_id}">'
            '<button class="button-secondary" type="button" '
            'data-reply="loved_hearing_this">I loved hearing this</button>'
            '<button class="button-secondary" type="button" '
            'data-reply="tell_me_more">Tell me more</button>'
            '</div>'
        )
    page = (TEMPLATES_DIR / "share.html").read_text(encoding="utf-8")
    page = (
        page.replace("{{contact_name}}", safe_name)
        .replace("{{audio_url}}", safe_audio_url)
        .replace("{{reply_content}}", reply_content)
    )
    return HTMLResponse(page)


@app.post("/api/reply")
def reply(request: ReplyRequest) -> dict[str, object]:
    try:
        return _record_reply(request.interaction_id, request.reply)
    except LookupError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except RuntimeError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc


@app.get("/api/ledger")
def get_ledger() -> dict:
    return _ledger_response()


@app.post("/api/live-call")
def record_live_call(request: LiveCallRequest) -> dict[str, object]:
    try:
        return _record_live_call(request.contact_id)
    except LookupError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc


if __name__ == "__main__":
    import uvicorn

    uvicorn.run(app, host="0.0.0.0", port=get_bind_port())
