import base64
import io
import json
import wave
from datetime import datetime, timezone
from pathlib import Path

from dotenv import dotenv_values
from sarvamai import SarvamAI


PROJECT_DIR = Path(__file__).resolve().parent
ENV_PATH = PROJECT_DIR / ".env"
RUNS_DIR = PROJECT_DIR / "data"
MAX_STT_SECONDS = 30
TTS_SPEAKERS = {
    "Male": "shubh_hi_customer",
    "Female": "aparna_hi_customer",
}


class RelayProcessingError(RuntimeError):
    pass


def normalize_speaker_gender(value: str | None) -> str:
    if value is None:
        return "Female"

    normalized = value.strip().casefold()
    if normalized in {"male", "m"}:
        return "Male"
    if normalized in {"female", "f"}:
        return "Female"
    raise ValueError("speaker_gender must be Male or Female.")


def create_sarvam_client() -> SarvamAI:
    api_key = dotenv_values(ENV_PATH).get("SARVAM_API_KEY")
    if not api_key:
        raise RuntimeError("SARVAM_API_KEY is missing from .env.")
    return SarvamAI(api_subscription_key=api_key)


def _wav_chunks(audio_bytes: bytes) -> tuple[float, list[tuple[str, bytes]]]:
    try:
        with wave.open(io.BytesIO(audio_bytes), "rb") as source:
            params = source.getparams()
            frame_count = source.getnframes()
            duration = frame_count / params.framerate
            frames = source.readframes(frame_count)
    except (wave.Error, EOFError) as exc:
        raise ValueError("Voice note must be a valid WAV file.") from exc

    frames_per_chunk = params.framerate * MAX_STT_SECONDS
    chunks: list[tuple[str, bytes]] = []
    for index, start in enumerate(range(0, frame_count, frames_per_chunk), start=1):
        count = min(frames_per_chunk, frame_count - start)
        byte_start = start * params.nchannels * params.sampwidth
        byte_end = byte_start + count * params.nchannels * params.sampwidth
        buffer = io.BytesIO()
        with wave.open(buffer, "wb") as chunk:
            chunk.setnchannels(params.nchannels)
            chunk.setsampwidth(params.sampwidth)
            chunk.setframerate(params.framerate)
            chunk.writeframes(frames[byte_start:byte_end])
        chunks.append((f"chunk_{index}.wav", buffer.getvalue()))
    return duration, chunks


def _write_run_log(path: Path, record: dict) -> None:
    path.write_text(json.dumps(record, ensure_ascii=False, indent=2), encoding="utf-8")


def run_relay(
    audio_bytes: bytes,
    *,
    input_filename: str,
    source_language: str,
    target_language: str,
    speaker_gender: str,
) -> dict[str, str]:
    speaker_gender = normalize_speaker_gender(speaker_gender)
    if target_language != "hi-IN":
        raise ValueError(
            "Gender-matched Bulbul v4 Flash voices are configured for Hindi only."
        )

    input_duration, chunks = _wav_chunks(audio_bytes)
    timestamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%S%fZ")
    run_id = f"run_{timestamp}"
    log_path = RUNS_DIR / f"{run_id}.json"
    audio_path = RUNS_DIR / f"{run_id}.wav"
    if log_path.exists() or audio_path.exists():
        raise FileExistsError(f"Run output already exists: {run_id}")

    record = {
        "run_id": run_id,
        "input_filename": Path(input_filename).name,
        "input_duration_seconds": input_duration,
        "chunks_used": len(chunks),
        "source_language": source_language,
        "target_language": target_language,
        "speaker_gender": speaker_gender,
        "stt_model": "saaras:v4",
        "stt_mode": "codemix",
        "stt_language_code": source_language,
        "chunks": [],
        "translation_model": "mayura:v1",
        "translation_mode": "modern-colloquial",
        "translation_source_language_code": "auto",
        "translation_target_language_code": target_language,
        "translation_speaker_gender": speaker_gender,
        "tts_model": "bulbul:v4-flash",
        "tts_speaker": TTS_SPEAKERS[speaker_gender],
        "tts_language_code": target_language,
        "output_audio_codec": "wav",
        "status": "running",
    }
    client = create_sarvam_client()
    try:
        transcripts = []
        for chunk_name, chunk_bytes in chunks:
            response = client.speech_to_text.transcribe(
                file=(chunk_name, io.BytesIO(chunk_bytes), "audio/wav"),
                model="saaras:v4",
                mode="codemix",
                language_code=source_language,
            )
            transcripts.append(response.transcript.strip())
            record["chunks"].append(
                {
                    "filename": chunk_name,
                    "transcript": response.transcript,
                }
            )

        transcript = " ".join(part for part in transcripts if part)
        record["transcript"] = transcript

        translation = client.text.translate(
            input=transcript,
            source_language_code="auto",
            target_language_code=target_language,
            speaker_gender=speaker_gender,
            model="mayura:v1",
            mode="modern-colloquial",
        )
        translated_text = translation.translated_text
        record["translated_text"] = translated_text

        speech = client.text_to_speech.convert(
            text=translated_text,
            language_code=target_language,
            model="bulbul:v4-flash",
            speaker=TTS_SPEAKERS[speaker_gender],
            output_audio_codec="wav",
        )
        if not speech.audios:
            raise RelayProcessingError("Text-to-speech response contained no audio.")

        output_bytes = base64.b64decode(speech.audios[0], validate=True)
        with wave.open(io.BytesIO(output_bytes), "rb") as output:
            record["output_duration_seconds"] = output.getnframes() / output.getframerate()
        audio_path.write_bytes(output_bytes)
        record["output_audio_path"] = str(audio_path)
        record["status"] = "completed"
    except Exception as exc:
        key = dotenv_values(ENV_PATH).get("SARVAM_API_KEY", "")
        message = str(exc)
        if key:
            message = message.replace(key, "[REDACTED]")
        record["status"] = "failed"
        record["error"] = f"{type(exc).__name__}: {message}"
        _write_run_log(log_path, record)
        raise RelayProcessingError(record["error"]) from None

    _write_run_log(log_path, record)
    return {
        "run_id": run_id,
        "transcript": record["transcript"],
        "translated_text": record["translated_text"],
        "audio_url": f"/api/audio/{audio_path.name}",
        "target_language": target_language,
        "speaker_gender": speaker_gender,
    }
