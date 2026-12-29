import base64
import io
import json
import os
import re
import wave
from datetime import datetime, timezone
from pathlib import Path

import httpx
from dotenv import dotenv_values
from sarvamai import SarvamAI
from sarvamai.core.api_error import ApiError


PROJECT_DIR = Path(__file__).resolve().parent
ENV_PATH = PROJECT_DIR / ".env"
RUNS_DIR = PROJECT_DIR / "data"
MAX_STT_SECONDS = 30
TTS_LANGUAGE_CONFIG = {
    "hi-IN": {
        "model": "bulbul:v4-flash",
        "Male": "shubh_hi_customer",
        "Female": "aparna_hi_customer",
    },
    "ta-IN": {
        "model": "bulbul:v3",
        "Male": "ratan",
        "Female": "ishita",
    },
    "te-IN": {
        "model": "bulbul:v3",
        "Male": "shubh",
        "Female": "neha",
    },
    "kn-IN": {
        "model": "bulbul:v3",
        "Male": "shubh",
        "Female": "neha",
    },
    "bn-IN": {
        "model": "bulbul:v3",
        "Male": "rehan",
        "Female": "roopa",
    },
    "mr-IN": {
        "model": "bulbul:v3",
        "Male": "ratan",
        "Female": "priya",
    },
    "gu-IN": {
        "model": "bulbul:v3",
        "Male": "ratan",
        "Female": "priya",
    },
    "ml-IN": {
        "model": "bulbul:v3",
        "Male": "shubh",
        "Female": "pooja",
    },
    "pa-IN": {
        "model": "bulbul:v3",
        "Male": "mani",
        "Female": "roopa",
    },
    "od-IN": {
        "model": "bulbul:v3",
        "Male": "shubh",
        "Female": "ritu",
    },
    "en-IN": {
        "model": "bulbul:v4-flash",
        "Male": "shubh_en_recovery",
        "Female": "aparna_en_companion",
    },
}
VOICE_CLONING_LANGUAGE_CODES = frozenset(TTS_LANGUAGE_CONFIG)
WORD_PATTERN = re.compile(r"[\w]+(?:['’][\w]+)*", re.UNICODE)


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


def validate_target_language(value: str) -> str:
    if value not in TTS_LANGUAGE_CONFIG:
        supported = ", ".join(TTS_LANGUAGE_CONFIG)
        raise ValueError(
            f"Unsupported target_language. Choose one of: {supported}."
        )
    return value


def _get_setting(name: str) -> str | None:
    env_value = os.getenv(name)
    if env_value:
        return env_value
    return dotenv_values(ENV_PATH).get(name)


def create_sarvam_client() -> SarvamAI:
    api_key = _get_setting("SARVAM_API_KEY")
    if not api_key:
        raise RuntimeError("SARVAM_API_KEY is missing from environment and .env.")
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


def _terminal_punctuation(text: str) -> bool:
    return bool(re.search(r"[.!?…][\"'’”)\]]*\s*$", text))


def _stitch_transcripts(transcripts: list[str]) -> str:
    stitched = ""
    for transcript in transcripts:
        next_text = transcript.strip()
        if not next_text:
            continue
        if not stitched:
            stitched = next_text
            continue

        left_tokens = list(WORD_PATTERN.finditer(stitched))
        right_tokens = list(WORD_PATTERN.finditer(next_text))
        overlap = 0
        max_overlap = min(len(left_tokens), len(right_tokens))
        for size in range(max_overlap, 0, -1):
            left_overlap = left_tokens[-size:]
            right_overlap = right_tokens[:size]
            if not all(
                left.group().casefold() == right.group().casefold()
                for left, right in zip(left_overlap, right_overlap)
            ):
                continue
            if size == 1:
                # A lone repeated word may be intentional; require a punctuated seam.
                left_tail = stitched[left_overlap[-1].end():]
                right_tail = next_text[right_overlap[-1].end():]
                if not (
                    _terminal_punctuation(left_tail)
                    and re.match(r"^\s*[.!?…]", right_tail)
                ):
                    continue
            overlap = size
            break

        if not overlap:
            stitched = f"{stitched.rstrip()} {next_text}"
            continue

        left_end = left_tokens[-1].end()
        right_end = right_tokens[overlap - 1].end()
        right_tail = next_text[right_end:]
        duplicate_punctuation = re.match(r"^\s*([,;:.!?…]+)", right_tail)
        if duplicate_punctuation:
            if not _terminal_punctuation(stitched[left_end:]):
                stitched = f"{stitched.rstrip()}{duplicate_punctuation.group(1)}"
            right_tail = right_tail[duplicate_punctuation.end():]
        remainder = right_tail.lstrip()
        if remainder:
            stitched = f"{stitched.rstrip()} {remainder}"
    return stitched


def _voice_cloning_settings(speaker_gender: str) -> tuple[bool, str | None]:
    enabled_value = _get_setting("SARVAM_VOICE_CLONING_ENABLED") or ""
    enabled = enabled_value.strip().casefold() == "true"
    configured_voice_id = _get_setting(f"SARVAM_{speaker_gender.upper()}_VOICE_ID") or ""
    configured_voice_id = configured_voice_id.strip() if configured_voice_id else ""
    return enabled, configured_voice_id or None


def _safe_error_details(error: Exception) -> str:
    if isinstance(error, ApiError):
        details = ["ApiError"]
        if error.status_code is not None:
            details.append(f"HTTP {error.status_code}")
        body = error.body
        if isinstance(body, dict):
            error_body = body.get("error", body)
            code = error_body.get("code") if isinstance(error_body, dict) else None
            if isinstance(code, str) and re.fullmatch(r"[A-Za-z0-9_.-]{1,64}", code):
                details.append(f"code={code}")
        if len(details) > 1:
            return f"{details[0]} ({', '.join(details[1:])})"
        return details[0]
    if isinstance(error, httpx.HTTPError):
        return f"{type(error).__name__}"
    return type(error).__name__


def _configured_clone_voice(
    client: SarvamAI, speaker_gender: str, voice_id: str
) -> tuple[str | None, str | None]:
    try:
        response = client.voice_cloning.list_voices(
            gender=speaker_gender.casefold(),
            limit=200,
        )
    except (ApiError, httpx.HTTPError) as exc:
        return None, f"voice_library_check_failed: {_safe_error_details(exc)}"

    for voice in response.data.voices:
        if (
            voice.id == voice_id
            and voice.status.casefold() == "active"
            and voice.source.casefold() == "cloned"
            and (voice.gender or "").casefold() == speaker_gender.casefold()
        ):
            return voice_id, None
    return None, "configured_voice_not_active_or_gender_mismatched"


def _synthesize_audio(
    client: SarvamAI,
    text: str,
    *,
    target_language: str,
    speaker_gender: str,
    voice_cloning_config: tuple[bool, str | None] | None = None,
) -> tuple[bytes, dict[str, object]]:
    target_language = validate_target_language(target_language)
    speaker_gender = normalize_speaker_gender(speaker_gender)
    voice_config = TTS_LANGUAGE_CONFIG[target_language]
    model = voice_config["model"]
    speaker = voice_config[speaker_gender]
    if voice_cloning_config is None:
        cloning_enabled, configured_voice_id = _voice_cloning_settings(speaker_gender)
    else:
        cloning_enabled, configured_voice_id = voice_cloning_config
    voice_info: dict[str, object] = {
        "tts_voice_type": "standard",
        "tts_model": model,
        "voice_cloning_enabled": cloning_enabled,
        "voice_cloning_voice_id_configured": bool(configured_voice_id),
        "voice_cloning_used": False,
        "voice_cloning_fallback_reason": None,
    }

    if not cloning_enabled:
        voice_info["voice_cloning_fallback_reason"] = "disabled"
    elif not configured_voice_id:
        voice_info["voice_cloning_fallback_reason"] = "no_configured_voice_id"
    elif target_language not in VOICE_CLONING_LANGUAGE_CODES:
        voice_info["voice_cloning_fallback_reason"] = (
            "target_language_not_supported_by_voice_cloning"
        )
    else:
        voice_id, fallback_reason = _configured_clone_voice(
            client,
            speaker_gender,
            configured_voice_id,
        )
        if voice_id is None:
            voice_info["voice_cloning_fallback_reason"] = fallback_reason
        else:
            try:
                cloned_speech = client.voice_cloning.convert(
                    text=text,
                    voice_id=voice_id,
                    language_code=target_language,
                    output_audio_codec="wav",
                )
            except (ApiError, httpx.HTTPError) as exc:
                voice_info["voice_cloning_fallback_reason"] = (
                    f"clone_request_failed: {_safe_error_details(exc)}"
                )
            else:
                if not cloned_speech.audio_b64:
                    raise RelayProcessingError(
                        "Voice-cloning response contained no audio."
                    )
                voice_info["tts_voice_type"] = "cloned"
                voice_info["tts_model"] = "instant-voice-cloning"
                voice_info["voice_cloning_used"] = True
                return (
                    base64.b64decode(cloned_speech.audio_b64, validate=True),
                    voice_info,
                )

    speech = client.text_to_speech.convert(
        text=text,
        language_code=target_language,
        model=model,
        speaker=speaker,
        output_audio_codec="wav",
    )
    if not speech.audios:
        raise RelayProcessingError("Text-to-speech response contained no audio.")
    return base64.b64decode(speech.audios[0], validate=True), voice_info


def run_relay(
    audio_bytes: bytes,
    *,
    input_filename: str,
    source_language: str,
    target_language: str,
    speaker_gender: str,
    voice_cloning_config: tuple[bool, str | None] | None = None,
) -> dict[str, str]:
    speaker_gender = normalize_speaker_gender(speaker_gender)
    target_language = validate_target_language(target_language)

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
        "tts_model": TTS_LANGUAGE_CONFIG[target_language]["model"],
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

        transcript = _stitch_transcripts(transcripts)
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

        output_bytes, voice_info = _synthesize_audio(
            client,
            translated_text,
            target_language=target_language,
            speaker_gender=speaker_gender,
            voice_cloning_config=voice_cloning_config,
        )
        record.update(voice_info)
        with wave.open(io.BytesIO(output_bytes), "rb") as output:
            record["output_duration_seconds"] = output.getnframes() / output.getframerate()
        audio_path.write_bytes(output_bytes)
        record["output_audio_path"] = str(audio_path)
        record["status"] = "completed"
    except Exception as exc:
        message = _safe_error_details(exc)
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
