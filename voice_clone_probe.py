import json
import sys
import wave
from pathlib import Path

import httpx
from dotenv import dotenv_values
from sarvamai import SarvamAI
from sarvamai.core.api_error import ApiError

from sarvam_pipeline import RelayProcessingError, run_relay


PROJECT_DIR = Path(__file__).resolve().parent
ENV_PATH = PROJECT_DIR / ".env"
REFERENCE_AUDIO_PATH = PROJECT_DIR / "voice_ref_male_boosted.wav"
RELAY_AUDIO_PATH = PROJECT_DIR / "sample_hinglish_long.wav"
RUNS_DIR = PROJECT_DIR / "data"
VOICE_NAME = "grandmas-voicemail-male-probe"
MAX_CREATE_BYTES = 50 * 1024 * 1024
MAX_CREATE_SECONDS = 60


def _validate_wav(
    path: Path, *, voice_creation_limits: bool = True
) -> tuple[int, float]:
    if path.suffix.casefold() != ".wav":
        raise ValueError("Voice-cloning reference must be a WAV file.")
    size_bytes = path.stat().st_size
    if voice_creation_limits and size_bytes > MAX_CREATE_BYTES:
        raise ValueError("Voice-cloning reference exceeds the 50 MB API limit.")
    with wave.open(str(path), "rb") as audio:
        duration = audio.getnframes() / audio.getframerate()
        if voice_creation_limits and duration < 5:
            raise ValueError("Voice-cloning reference must be at least 5 seconds.")
        if audio.getcomptype() != "NONE":
            raise ValueError("Voice-cloning reference must use uncompressed WAV audio.")
    return size_bytes, duration


def _safe_create_error(error: Exception, api_key: str) -> dict[str, object]:
    report: dict[str, object] = {"type": type(error).__name__}
    if isinstance(error, ApiError):
        report["status_code"] = error.status_code
        body = error.body
        details = body.get("error", body) if isinstance(body, dict) else {}
        if isinstance(details, dict):
            for field in (
                "code",
                "message",
                "request_id",
                "attempt_id",
                "failure_reasons",
                "failed_checks",
            ):
                value = details.get(field)
                if value is not None:
                    text = json.dumps(value, ensure_ascii=False) if not isinstance(value, str) else value
                    report[field] = text.replace(api_key, "[REDACTED]") if api_key else text
    return report


def _is_active_male_voice(client: SarvamAI, voice_id: str) -> bool:
    response = client.voice_cloning.list_voices(
        gender="male",
        limit=200,
        request_options={"max_retries": 0},
    )
    return any(
        voice.id == voice_id
        and voice.status.casefold() == "active"
        and voice.source.casefold() == "cloned"
        and (voice.gender or "").casefold() == "male"
        for voice in response.data.voices
    )


def _probe_voice_name_exists(client: SarvamAI) -> bool:
    response = client.voice_cloning.list_voices(
        search=VOICE_NAME,
        limit=200,
        request_options={"max_retries": 0},
    )
    return any(voice.name == VOICE_NAME for voice in response.data.voices)


def main() -> int:
    try:
        reference_size, reference_duration = _validate_wav(REFERENCE_AUDIO_PATH)
        _validate_wav(RELAY_AUDIO_PATH, voice_creation_limits=False)
    except (OSError, ValueError, wave.Error) as exc:
        print(f"Preflight failed: {type(exc).__name__}: {exc}")
        return 2
    if reference_duration > MAX_CREATE_SECONDS:
        print("Preflight note: Sarvam processes only the first 60 seconds of this clip.")

    api_key = dotenv_values(ENV_PATH).get("SARVAM_API_KEY")
    if not api_key:
        print("Create skipped: SARVAM_API_KEY is missing from .env.")
        return 2

    client = SarvamAI(api_subscription_key=api_key)
    try:
        if _probe_voice_name_exists(client):
            print("Create skipped: the probe voice already exists and is active.")
            return 2
    except (ApiError, httpx.HTTPError) as exc:
        print(
            "CREATE_PREFLIGHT_FAILED "
            + json.dumps(_safe_create_error(exc, api_key), ensure_ascii=True)
        )
        return 2

    try:
        with REFERENCE_AUDIO_PATH.open("rb") as reference_audio:
            created = client.voice_cloning.create_voice(
                file=(
                    REFERENCE_AUDIO_PATH.name,
                    reference_audio,
                    "audio/wav",
                ),
                name=VOICE_NAME,
                language="hi-IN",
                gender="male",
                request_options={"max_retries": 0},
            )
    except (ApiError, httpx.HTTPError) as exc:
        print(
            "CREATE_FAILED "
            + json.dumps(_safe_create_error(exc, api_key), ensure_ascii=True)
        )
        print("Fallback remains available: Bulbul v4 Flash speaker=shubh_hi_customer.")
        return 3

    voice_id = created.data.voice_id
    print(
        "CREATE_SUCCEEDED "
        + json.dumps(
            {
                "voice_id": voice_id,
                "status": created.data.status,
                "reference_size_bytes": reference_size,
                "reference_duration_seconds": round(reference_duration, 6),
            },
            ensure_ascii=True,
        )
    )

    try:
        active = _is_active_male_voice(client, voice_id)
    except (ApiError, httpx.HTTPError) as exc:
        print(
            "VOICE_LIST_CONFIRMATION_FAILED "
            + json.dumps(_safe_create_error(exc, api_key), ensure_ascii=True)
        )
        return 4
    if not active:
        print("VOICE_LIST_CONFIRMATION_FAILED status=not_active_or_gender_mismatched")
        return 4
    print("VOICE_LIST_CONFIRMED active=true gender=male")

    try:
        relay_response = run_relay(
            RELAY_AUDIO_PATH.read_bytes(),
            input_filename=RELAY_AUDIO_PATH.name,
            source_language="hi-IN",
            target_language="hi-IN",
            speaker_gender="Male",
            voice_cloning_config=(True, voice_id),
        )
    except RelayProcessingError as exc:
        safe_message = str(exc).replace(api_key, "[REDACTED]")
        print(f"RELAY_FAILED {safe_message}")
        return 5

    run_id = relay_response["run_id"]
    log_path = RUNS_DIR / f"{run_id}.json"
    audio_path = RUNS_DIR / f"{run_id}.wav"
    run_record = json.loads(log_path.read_text(encoding="utf-8"))
    with wave.open(str(audio_path), "rb") as generated_audio:
        output_duration = generated_audio.getnframes() / generated_audio.getframerate()
    print("RELAY_RESPONSE " + json.dumps(relay_response, ensure_ascii=True))
    print(
        "RELAY_ARTIFACTS "
        + json.dumps(
            {
                "audio_path": str(audio_path),
                "log_path": str(log_path),
                "input_duration_seconds": run_record["input_duration_seconds"],
                "output_duration_seconds": round(output_duration, 6),
                "chunks_used": run_record["chunks_used"],
                "speaker_gender": run_record["speaker_gender"],
                "tts_model": run_record["tts_model"],
                "tts_voice_type": run_record["tts_voice_type"],
                "tts_speaker": run_record["tts_speaker"],
                "voice_cloning_used": run_record["voice_cloning_used"],
                "voice_cloning_fallback_reason": run_record[
                    "voice_cloning_fallback_reason"
                ],
            },
            ensure_ascii=True,
        )
    )
    return 0


if __name__ == "__main__":
    sys.exit(main())
