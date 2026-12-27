import base64
import os
import tempfile
import unittest
import wave
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

from fastapi.testclient import TestClient
from sarvamai.core.api_error import ApiError

import app
import sarvam_pipeline
import voice_clone_probe


class TranscriptStitchingTests(unittest.TestCase):
    def test_removes_case_insensitive_repeated_sentence_boundary(self):
        transcript = sarvam_pipeline._stitch_transcripts(
            ["My cousin's Engagement?", "engagement. The date is set."]
        )

        self.assertEqual(transcript, "My cousin's Engagement? The date is set.")

    def test_preserves_legitimate_repeated_word_without_sentence_boundary(self):
        transcript = sarvam_pipeline._stitch_transcripts(
            ["I was very", "very happy."]
        )

        self.assertEqual(transcript, "I was very very happy.")

    def test_removes_multiword_chunk_overlap_case_insensitively(self):
        transcript = sarvam_pipeline._stitch_transcripts(
            ["We discussed the family engagement", "the FAMILY engagement yesterday."]
        )

        self.assertEqual(transcript, "We discussed the family engagement yesterday.")


class VoiceSynthesisTests(unittest.TestCase):
    def _standard_speech(self):
        return SimpleNamespace(audios=[base64.b64encode(b"standard-wav").decode("ascii")])

    def test_disabled_cloning_uses_gender_matched_standard_voice(self):
        for gender, expected_speaker in (
            ("Male", "shubh_hi_customer"),
            ("Female", "aparna_hi_customer"),
        ):
            with self.subTest(gender=gender):
                client = SimpleNamespace(
                    text_to_speech=SimpleNamespace(
                        convert=unittest.mock.Mock(return_value=self._standard_speech())
                    ),
                    voice_cloning=unittest.mock.Mock(),
                )
                with patch.object(
                    sarvam_pipeline,
                    "_voice_cloning_settings",
                    return_value=(False, None),
                ):
                    audio, info = sarvam_pipeline._synthesize_audio(
                        client,
                        "नमस्ते",
                        target_language="hi-IN",
                        speaker_gender=gender,
                    )

                self.assertEqual(audio, b"standard-wav")
                client.text_to_speech.convert.assert_called_once_with(
                    text="नमस्ते",
                    language_code="hi-IN",
                    model="bulbul:v4-flash",
                    speaker=expected_speaker,
                    output_audio_codec="wav",
                )
                self.assertFalse(info["voice_cloning_used"])
                self.assertEqual(info["tts_speaker"], expected_speaker)

    def test_clone_uses_only_an_active_voice_with_matching_gender(self):
        matching_voice = SimpleNamespace(
            id="configured-id",
            status="active",
            source="cloned",
            gender="male",
        )
        clone_audio = base64.b64encode(b"cloned-wav").decode("ascii")
        client = SimpleNamespace(
            voice_cloning=SimpleNamespace(
                list_voices=unittest.mock.Mock(
                    return_value=SimpleNamespace(
                        data=SimpleNamespace(voices=[matching_voice])
                    )
                ),
                convert=unittest.mock.Mock(
                    return_value=SimpleNamespace(audio_b64=clone_audio)
                ),
            ),
            text_to_speech=SimpleNamespace(convert=unittest.mock.Mock()),
        )
        with patch.object(
            sarvam_pipeline,
            "_voice_cloning_settings",
            return_value=(True, "configured-id"),
        ):
            audio, info = sarvam_pipeline._synthesize_audio(
                client,
                "नमस्ते",
                target_language="hi-IN",
                speaker_gender="Male",
            )

        self.assertEqual(audio, b"cloned-wav")
        client.voice_cloning.convert.assert_called_once_with(
            text="नमस्ते",
            voice_id="configured-id",
            language_code="hi-IN",
            output_audio_codec="wav",
        )
        client.text_to_speech.convert.assert_not_called()
        self.assertTrue(info["voice_cloning_used"])
        self.assertEqual(info["tts_voice_type"], "cloned")
        self.assertEqual(info["tts_model"], "instant-voice-cloning")

    def test_gender_mismatched_clone_uses_standard_voice(self):
        mismatched_voice = SimpleNamespace(
            id="configured-id",
            status="active",
            source="cloned",
            gender="female",
        )
        standard_tts = SimpleNamespace(
            convert=unittest.mock.Mock(return_value=self._standard_speech())
        )
        client = SimpleNamespace(
            voice_cloning=SimpleNamespace(
                list_voices=unittest.mock.Mock(
                    return_value=SimpleNamespace(
                        data=SimpleNamespace(voices=[mismatched_voice])
                    )
                ),
                convert=unittest.mock.Mock(),
            ),
            text_to_speech=standard_tts,
        )
        with patch.object(
            sarvam_pipeline,
            "_voice_cloning_settings",
            return_value=(True, "configured-id"),
        ):
            _, info = sarvam_pipeline._synthesize_audio(
                client,
                "नमस्ते",
                target_language="hi-IN",
                speaker_gender="Male",
            )

        client.voice_cloning.convert.assert_not_called()
        self.assertEqual(
            standard_tts.convert.call_args.kwargs["speaker"],
            "shubh_hi_customer",
        )
        self.assertEqual(
            info["voice_cloning_fallback_reason"],
            "configured_voice_not_active_or_gender_mismatched",
        )

    def test_clone_api_error_falls_back_to_same_gender_voice(self):
        for gender, expected_speaker in (
            ("Male", "shubh_hi_customer"),
            ("Female", "aparna_hi_customer"),
        ):
            with self.subTest(gender=gender):
                voice = SimpleNamespace(
                    id="configured-id",
                    status="active",
                    source="cloned",
                    gender=gender.casefold(),
                )
                clone_api = SimpleNamespace(
                    list_voices=unittest.mock.Mock(
                        return_value=SimpleNamespace(data=SimpleNamespace(voices=[voice]))
                    ),
                    convert=unittest.mock.Mock(
                        side_effect=ApiError(
                            status_code=503,
                            body={"error": {"code": "model_call_error"}},
                        )
                    ),
                )
                standard_tts = SimpleNamespace(
                    convert=unittest.mock.Mock(return_value=self._standard_speech())
                )
                client = SimpleNamespace(
                    voice_cloning=clone_api,
                    text_to_speech=standard_tts,
                )
                with patch.object(
                    sarvam_pipeline,
                    "_voice_cloning_settings",
                    return_value=(True, "configured-id"),
                ):
                    audio, info = sarvam_pipeline._synthesize_audio(
                        client,
                        "नमस्ते",
                        target_language="hi-IN",
                        speaker_gender=gender,
                    )

                self.assertEqual(audio, b"standard-wav")
                standard_tts.convert.assert_called_once()
                self.assertEqual(
                    standard_tts.convert.call_args.kwargs["speaker"],
                    expected_speaker,
                )
                self.assertFalse(info["voice_cloning_used"])
                self.assertIn("HTTP 503", info["voice_cloning_fallback_reason"])
                self.assertIn("model_call_error", info["voice_cloning_fallback_reason"])
                self.assertNotIn("configured-id", str(info))

    def test_missing_voice_id_skips_clone_and_uses_standard_voice(self):
        standard_tts = SimpleNamespace(
            convert=unittest.mock.Mock(return_value=self._standard_speech())
        )
        clone_api = SimpleNamespace(
            list_voices=unittest.mock.Mock(),
            convert=unittest.mock.Mock(),
        )
        client = SimpleNamespace(text_to_speech=standard_tts, voice_cloning=clone_api)
        with patch.object(
            sarvam_pipeline,
            "_voice_cloning_settings",
            return_value=(True, None),
        ):
            _, info = sarvam_pipeline._synthesize_audio(
                client,
                "नमस्ते",
                target_language="hi-IN",
                speaker_gender="Female",
            )

        clone_api.list_voices.assert_not_called()
        clone_api.convert.assert_not_called()
        self.assertEqual(
            standard_tts.convert.call_args.kwargs["speaker"],
            "aparna_hi_customer",
        )
        self.assertEqual(
            info["voice_cloning_fallback_reason"],
            "no_configured_voice_id",
        )

    def test_fallback_tts_error_is_not_swallowed(self):
        voice = SimpleNamespace(
            id="configured-id",
            status="active",
            source="cloned",
            gender="male",
        )
        clone_api = SimpleNamespace(
            list_voices=unittest.mock.Mock(
                return_value=SimpleNamespace(data=SimpleNamespace(voices=[voice]))
            ),
            convert=unittest.mock.Mock(
                side_effect=ApiError(
                    status_code=503,
                    body={"error": {"code": "model_call_error"}},
                )
            ),
        )
        standard_error = ApiError(
            headers={"api-subscription-key": "must-not-be-logged"},
            status_code=402,
            body={
                "error": {
                    "code": "insufficient_quota_error",
                    "message": "must-not-be-logged",
                }
            },
        )
        client = SimpleNamespace(
            voice_cloning=clone_api,
            text_to_speech=SimpleNamespace(
                convert=unittest.mock.Mock(side_effect=standard_error)
            ),
        )
        with patch.object(
            sarvam_pipeline,
            "_voice_cloning_settings",
            return_value=(True, "configured-id"),
        ):
            with self.assertRaises(ApiError) as raised:
                sarvam_pipeline._synthesize_audio(
                    client,
                    "नमस्ते",
                    target_language="hi-IN",
                    speaker_gender="Male",
                )

        self.assertEqual(raised.exception.status_code, 402)
        safe_details = sarvam_pipeline._safe_error_details(raised.exception)
        self.assertIn("insufficient_quota_error", safe_details)
        self.assertNotIn("must-not-be-logged", safe_details)


class RelayRouteSmokeTests(unittest.TestCase):
    def test_bind_port_uses_valid_environment_port_and_safe_fallback(self):
        with patch.dict(os.environ, {"PORT": "4321"}, clear=False):
            self.assertEqual(app.get_bind_port(), 4321)
        with patch.dict(os.environ, {"PORT": "invalid"}, clear=False):
            self.assertEqual(app.get_bind_port(), 8000)
        with patch.dict(os.environ, {"PORT": "70000"}, clear=False):
            self.assertEqual(app.get_bind_port(), 8000)

    def test_brand_and_health_routes(self):
        with TestClient(app.app) as client:
            home = client.get("/")
            health = client.get("/health")
            favicon = client.get("/favicon.ico")
            ledger = client.get("/api/ledger")
            share = client.get("/share/test-interaction")

        self.assertEqual(home.status_code, 200)
        self.assertIn(b"/favicon.ico", home.content)
        self.assertIn(b"/static/logo.png", home.content)
        self.assertEqual(health.status_code, 200)
        self.assertEqual(health.json(), {"status": "ok"})
        self.assertEqual(favicon.status_code, 200)
        self.assertEqual(favicon.headers["content-type"], "image/x-icon")
        self.assertTrue(favicon.content.startswith(b"\x00\x00\x01\x00"))
        self.assertEqual(ledger.status_code, 200)
        self.assertIn("entries", ledger.json())
        self.assertEqual(share.status_code, 200)
        self.assertIn(b"/favicon.ico", share.content)
        self.assertIn(b"/static/logo.png", share.content)

    def test_relay_normalizes_gender_and_reaches_pipeline(self):
        with TestClient(app.app) as client:
            with patch(
                "app.run_relay",
                return_value={
                    "run_id": "run_test",
                    "transcript": "hello",
                    "translated_text": "नमस्ते",
                    "audio_url": "/api/audio/run_test.wav",
                    "target_language": "hi-IN",
                    "speaker_gender": "Male",
                },
            ) as run_relay:
                response = client.post(
                    "/api/relay",
                    files={"voice_note": ("note.wav", b"stub", "audio/wav")},
                    data={
                        "target_language": "hi-IN",
                        "speaker_gender": "m",
                    },
                )

        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json()["speaker_gender"], "Male")
        self.assertEqual(run_relay.call_args.kwargs["speaker_gender"], "Male")


class VoiceCloneProbePreflightTests(unittest.TestCase):
    def test_preflight_accepts_valid_pcm_wav_and_long_relay_input(self):
        with tempfile.TemporaryDirectory() as temporary_directory:
            short_path = Path(temporary_directory) / "reference.wav"
            long_path = Path(temporary_directory) / "relay.wav"
            for path, duration in ((short_path, 6), (long_path, 61)):
                with wave.open(str(path), "wb") as audio:
                    audio.setnchannels(1)
                    audio.setsampwidth(2)
                    audio.setframerate(8000)
                    audio.writeframes(b"\0\0" * 8000 * duration)

            size_bytes, duration_seconds = voice_clone_probe._validate_wav(short_path)
            long_size_bytes, long_duration_seconds = voice_clone_probe._validate_wav(
                long_path,
                voice_creation_limits=False,
            )

        self.assertGreater(size_bytes, 0)
        self.assertEqual(duration_seconds, 6)
        self.assertGreater(long_size_bytes, 0)
        self.assertEqual(long_duration_seconds, 61)


if __name__ == "__main__":
    unittest.main()
