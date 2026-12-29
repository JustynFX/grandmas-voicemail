import base64
import io
import json
import re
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
        for language, config in sarvam_pipeline.TTS_LANGUAGE_CONFIG.items():
            for gender, expected_speaker in config.items():
                if gender == "model":
                    continue
                with self.subTest(language=language, gender=gender):
                    client = SimpleNamespace(
                        text_to_speech=SimpleNamespace(
                            convert=unittest.mock.Mock(
                                return_value=self._standard_speech()
                            )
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
                            target_language=language,
                            speaker_gender=gender,
                        )

                    self.assertEqual(audio, b"standard-wav")
                    client.text_to_speech.convert.assert_called_once_with(
                        text="नमस्ते",
                        language_code=language,
                        model=config["model"],
                        speaker=expected_speaker,
                        output_audio_codec="wav",
                    )
                    self.assertFalse(info["voice_cloning_used"])
                    self.assertEqual(info["tts_model"], config["model"])
                    self.assertNotIn("tts_speaker", info)

    def test_configured_clone_is_synthesized_cross_lingually_for_english(self):
        voice = SimpleNamespace(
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
                        data=SimpleNamespace(voices=[voice])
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
                "Hello",
                target_language="en-IN",
                speaker_gender="Male",
            )

        self.assertEqual(audio, b"cloned-wav")
        client.voice_cloning.convert.assert_called_once_with(
            text="Hello",
            voice_id="configured-id",
            language_code="en-IN",
            output_audio_codec="wav",
        )
        self.assertTrue(info["voice_cloning_used"])

    def test_unsupported_locale_is_rejected_before_client_creation(self):
        with patch.object(sarvam_pipeline, "create_sarvam_client") as create_client:
            with self.assertRaisesRegex(
                ValueError,
                "Unsupported target_language.*hi-IN, ta-IN",
            ):
                sarvam_pipeline.run_relay(
                    b"not-a-wav",
                    input_filename="note.wav",
                    source_language="hi-IN",
                    target_language="as-IN",
                    speaker_gender="Female",
                )

        create_client.assert_not_called()


class VoiceCloneAndRelayTests(unittest.TestCase):
    @staticmethod
    def _standard_speech():
        return SimpleNamespace(audios=[base64.b64encode(b"standard-wav").decode("ascii")])

    @staticmethod
    def _wav_bytes():
        buffer = io.BytesIO()
        with wave.open(buffer, "wb") as audio:
            audio.setnchannels(1)
            audio.setsampwidth(2)
            audio.setframerate(8000)
            audio.writeframes(b"\0\0" * 800)
        return buffer.getvalue()

    def test_complete_mocked_relay_for_each_supported_language_and_gender(self):
        expected_speakers = {
            (language, gender): speaker
            for language, config in sarvam_pipeline.TTS_LANGUAGE_CONFIG.items()
            for gender, speaker in config.items()
            if gender != "model"
        }
        output_audio = base64.b64encode(self._wav_bytes()).decode("ascii")

        with tempfile.TemporaryDirectory() as temporary_directory:
            runs_directory = Path(temporary_directory)
            with patch.object(sarvam_pipeline, "RUNS_DIR", runs_directory):
                for (language, gender), expected_speaker in expected_speakers.items():
                    with self.subTest(language=language, gender=gender):
                        client = SimpleNamespace(
                            speech_to_text=SimpleNamespace(
                                transcribe=unittest.mock.Mock(
                                    return_value=SimpleNamespace(
                                        transcript="Hello there."
                                    )
                                )
                            ),
                            text=SimpleNamespace(
                                translate=unittest.mock.Mock(
                                    return_value=SimpleNamespace(
                                        translated_text="नमस्ते।"
                                    )
                                )
                            ),
                            text_to_speech=SimpleNamespace(
                                convert=unittest.mock.Mock(
                                    return_value=SimpleNamespace(
                                        audios=[output_audio]
                                    )
                                )
                            ),
                        )
                        with (
                            patch.object(
                                sarvam_pipeline,
                                "create_sarvam_client",
                                return_value=client,
                            ),
                            patch.object(
                                sarvam_pipeline,
                                "_voice_cloning_settings",
                                return_value=(False, None),
                            ),
                        ):
                            result = sarvam_pipeline.run_relay(
                                self._wav_bytes(),
                                input_filename="note.wav",
                                source_language="hi-IN",
                                target_language=language,
                                speaker_gender=gender,
                            )

                        client.text.translate.assert_called_once()
                        self.assertEqual(
                            client.text.translate.call_args.kwargs[
                                "target_language_code"
                            ],
                            language,
                        )
                        client.text_to_speech.convert.assert_called_once()
                        self.assertEqual(
                            client.text_to_speech.convert.call_args.kwargs["speaker"],
                            expected_speaker,
                        )
                        log = json.loads(
                            (runs_directory / f"{result['run_id']}.json").read_text(
                                encoding="utf-8"
                            )
                        )
                        self.assertEqual(log["status"], "completed")
                        self.assertEqual(log["chunks_used"], 1)
                        self.assertEqual(log["speaker_gender"], gender)
                        self.assertEqual(
                            log["tts_model"],
                            sarvam_pipeline.TTS_LANGUAGE_CONFIG[language]["model"],
                        )
                        self.assertNotIn("tts_speaker", log)
                        self.assertEqual(log["target_language"], language)
                        with wave.open(
                            str(runs_directory / f"{result['run_id']}.wav"), "rb"
                        ) as generated:
                            self.assertEqual(generated.getnframes(), 800)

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
        for language, gender, expected_speaker in (
            ("hi-IN", "Male", "shubh_hi_customer"),
            ("hi-IN", "Female", "aparna_hi_customer"),
            ("en-IN", "Male", "shubh_en_recovery"),
            ("en-IN", "Female", "aparna_en_companion"),
        ):
            with self.subTest(language=language, gender=gender):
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
                        target_language=language,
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
        self.assertEqual(share.status_code, 404)

    def test_relay_normalizes_gender_and_reaches_pipeline(self):
        with tempfile.TemporaryDirectory() as temporary_directory:
            ledger_path = Path(temporary_directory) / "ledger.json"
            with patch.object(app, "LEDGER_PATH", ledger_path), TestClient(app.app) as client:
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

    def test_relay_rejects_unoffered_target_language_with_422(self):
        with tempfile.TemporaryDirectory() as temporary_directory:
            ledger_path = Path(temporary_directory) / "ledger.json"
            with patch.object(app, "LEDGER_PATH", ledger_path), TestClient(app.app) as client:
                with patch("app.run_relay") as run_relay:
                    response = client.post(
                        "/api/relay",
                        files={"voice_note": ("note.wav", b"stub", "audio/wav")},
                        data={"target_language": "as-IN"},
                    )

        self.assertEqual(response.status_code, 422)
        self.assertIn("Unsupported target_language.", response.json()["detail"])
        self.assertIn("ta-IN", response.json()["detail"])
        self.assertIn("en-IN", response.json()["detail"])
        run_relay.assert_not_called()


class WarmthLedgerTests(unittest.TestCase):
    def setUp(self):
        self.temporary_directory = tempfile.TemporaryDirectory()
        self.ledger_path = Path(self.temporary_directory.name) / "ledger.json"
        self.runs_directory = Path(self.temporary_directory.name) / "runs"
        self.runs_directory.mkdir()
        self.ledger_patcher = patch.object(app, "LEDGER_PATH", self.ledger_path)
        self.ledger_patcher.start()
        self.runs_patcher = patch.object(app, "RUNS_DIR", self.runs_directory)
        self.runs_patcher.start()
        self.addCleanup(self.temporary_directory.cleanup)
        self.addCleanup(self.ledger_patcher.stop)
        self.addCleanup(self.runs_patcher.stop)
        self.client = TestClient(app.app)
        self.addCleanup(self.client.close)

    @staticmethod
    def _wav_bytes():
        buffer = io.BytesIO()
        with wave.open(buffer, "wb") as audio:
            audio.setnchannels(1)
            audio.setsampwidth(2)
            audio.setframerate(8000)
            audio.writeframes(b"\0\0" * 800)
        return buffer.getvalue()

    def _post_relay(
        self,
        contact_name="Mom",
        follow_up_asked="false",
        contact_id=None,
    ):
        form_data = {
            "target_language": "hi-IN",
            "contact_name": contact_name,
            "follow_up_asked": follow_up_asked,
            "prompt_message": "How have you been?",
        }
        if contact_id is not None:
            form_data["contact_id"] = contact_id
        with patch(
            "app.run_relay",
            return_value={
                "run_id": "run_test",
                "transcript": "hello",
                "translated_text": "नमस्ते",
                "audio_url": "/api/audio/run_test.wav",
                "target_language": "hi-IN",
                "speaker_gender": "Female",
            },
        ):
            return self.client.post(
                "/api/relay",
                files={"voice_note": ("note.wav", b"stub", "audio/wav")},
                data=form_data,
            )

    def test_relay_persists_contact_and_escalates_at_three_relays(self):
        first = self._post_relay(follow_up_asked="true")
        second = self._post_relay(contact_name="  mom  ")
        third = self._post_relay()

        self.assertEqual(first.status_code, 200)
        self.assertFalse(first.json()["escalation_nudge"])
        self.assertFalse(second.json()["escalation_nudge"])
        self.assertTrue(third.json()["escalation_nudge"])
        self.assertEqual(first.json()["contact_id"], "mom")

        ledger = self.client.get("/api/ledger").json()
        self.assertEqual(len(ledger["contacts"]), 1)
        contact = ledger["contacts"][0]
        self.assertEqual(contact["relay_count"], 3)
        self.assertEqual(contact["follow_ups_asked"], 1)
        self.assertTrue(contact["escalation_nudge"])
        self.assertEqual(len(ledger["entries"]), 3)

    def test_selected_contact_id_reuses_existing_contact(self):
        created = self._post_relay(contact_name="Sayu")
        contact_id = created.json()["contact_id"]

        reused = self._post_relay(contact_name="Sayu", contact_id=contact_id)

        self.assertEqual(reused.status_code, 200)
        self.assertEqual(reused.json()["contact_id"], contact_id)
        contacts = self.client.get("/api/ledger").json()["contacts"]
        self.assertEqual(len(contacts), 1)
        self.assertEqual(contacts[0]["relay_count"], 2)

    def test_invalid_selected_contact_is_rejected_before_relay(self):
        with patch("app.run_relay") as run_relay:
            response = self.client.post(
                "/api/relay",
                files={"voice_note": ("note.wav", b"stub", "audio/wav")},
                data={
                    "target_language": "hi-IN",
                    "contact_name": "Sayu",
                    "contact_id": "missing-contact",
                },
            )

        self.assertEqual(response.status_code, 422)
        self.assertEqual(
            response.json()["detail"],
            "The selected contact no longer exists.",
        )
        run_relay.assert_not_called()

    def test_preset_reply_records_depth_and_rejects_duplicate(self):
        relay = self._post_relay(follow_up_asked="true")
        interaction_id = relay.json()["interaction_id"]

        response = self.client.post(
            "/api/reply",
            json={
                "interaction_id": interaction_id,
                "reply": "tell_me_more",
            },
        )

        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json()["reply_label"], "Tell me more")
        self.assertTrue(response.json()["follow_up_received"])
        self.assertTrue(response.json()["reply_received_at"])
        duplicate = self.client.post(
            "/api/reply",
            json={
                "interaction_id": interaction_id,
                "reply": "loved_hearing_this",
            },
        )
        self.assertEqual(duplicate.status_code, 409)

        contact = self.client.get("/api/ledger").json()["contacts"][0]
        self.assertEqual(contact["replies_received"], 1)
        self.assertEqual(contact["follow_ups_received"], 1)

    def test_invalid_or_unknown_replies_are_rejected(self):
        invalid = self.client.post(
            "/api/reply",
            json={"interaction_id": "missing", "reply": "send_audio"},
        )
        unknown = self.client.post(
            "/api/reply",
            json={
                "interaction_id": "missing",
                "reply": "loved_hearing_this",
            },
        )

        self.assertEqual(invalid.status_code, 422)
        self.assertEqual(unknown.status_code, 404)

    def test_live_call_records_date_and_resets_escalation_counter(self):
        for _ in range(3):
            self._post_relay()
        contact_id = self.client.get("/api/ledger").json()["contacts"][0]["id"]

        response = self.client.post(
            "/api/live-call",
            json={"contact_id": contact_id},
        )

        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json()["relays_since_live_call"], 0)
        self.assertFalse(response.json()["escalation_nudge"])
        self.assertIsNotNone(response.json()["last_live_call"])

        self._post_relay()
        contact = self.client.get("/api/ledger").json()["contacts"][0]
        self.assertEqual(contact["relay_count"], 4)
        self.assertEqual(contact["relays_since_live_call"], 1)
        self.assertFalse(contact["escalation_nudge"])

    def test_ambient_prompts_prefill_the_relay_thought_starter(self):
        template = (Path(app.PROJECT_DIR) / "templates" / "index.html").read_text(
            encoding="utf-8"
        )
        javascript = (Path(app.PROJECT_DIR) / "static" / "app.js").read_text(
            encoding="utf-8"
        )
        prompts_javascript = (
            Path(app.PROJECT_DIR) / "static" / "ambient_prompts.js"
        ).read_text(encoding="utf-8")

        self.assertIn('id="prompt-message"', template)
        self.assertIn('id="ambient-prompts"', template)
        self.assertIn('id="shuffle-prompts"', template)
        self.assertNotIn(
            "A call nudge appears after three relays since your last live call",
            template,
        )
        self.assertIn('id: "book"', prompts_javascript)
        self.assertIn('id: "receipt"', prompts_javascript)
        self.assertIn('id: "workout-pr"', prompts_javascript)
        self.assertIn("promptField.value = prompt.message", javascript)
        self.assertIn("relayForm.elements.follow_up_asked.checked = true", javascript)
        self.assertIn("seededAmbientPromptOrder", javascript)
        self.assertIn("randomAmbientPromptOrder", javascript)
        self.assertIn("selectedContactId", javascript)
        self.assertIn('contact_id', javascript)

    def test_target_language_selector_matches_safe_pipeline_allowlist(self):
        template = (Path(app.PROJECT_DIR) / "templates" / "index.html").read_text(
            encoding="utf-8"
        )

        selector = re.search(
            r'<select name="target_language"[^>]*>(.*?)</select>',
            template,
            re.DOTALL,
        )
        self.assertIsNotNone(selector)
        language_options = set(
            re.findall(r'<option value="([^"]+)">', selector.group(1))
        )
        self.assertIn('<option value="hi-IN">Hindi</option>', template)
        self.assertEqual(language_options, set(sarvam_pipeline.TTS_LANGUAGE_CONFIG))
        self.assertEqual(len(language_options), 11)
        for config in sarvam_pipeline.TTS_LANGUAGE_CONFIG.values():
            self.assertEqual(set(config) - {"model"}, {"Male", "Female"})
            self.assertIn(config["model"], {"bulbul:v3", "bulbul:v4-flash"})
        self.assertIn('id="contact-hint"', template)

    def test_health_and_favicon_endpoints(self):
        health = self.client.get("/health")
        favicon = self.client.get("/favicon.ico")
        app_script = self.client.get("/static/app.js")
        prompts_script = self.client.get("/static/ambient_prompts.js")
        contacts_script = self.client.get("/static/contact_matching.js")
        share_script = self.client.get("/static/share.js")

        self.assertEqual(health.status_code, 200)
        self.assertEqual(health.json(), {"status": "ok"})
        self.assertEqual(favicon.status_code, 200)
        self.assertEqual(favicon.headers["content-type"], "image/x-icon")
        self.assertTrue(favicon.content.startswith(b"\x00\x00\x01\x00"))
        self.assertEqual(app_script.status_code, 200)
        self.assertEqual(prompts_script.status_code, 200)
        self.assertEqual(contacts_script.status_code, 200)
        self.assertEqual(share_script.status_code, 200)

    def test_share_page_plays_audio_and_records_either_preset_reply(self):
        relay = self._post_relay(contact_name="<script>alert(1)</script>")
        interaction_id = relay.json()["interaction_id"]
        audio_path = self.runs_directory / "run_test.wav"
        audio_path.write_bytes(self._wav_bytes())

        share = self.client.get(relay.json()["share_url"])
        self.assertEqual(share.status_code, 200)
        self.assertIn('href="/favicon.ico"', share.text)
        self.assertIn('src="/static/logo.png"', share.text)
        self.assertIn("&lt;script&gt;alert(1)&lt;/script&gt;", share.text)
        self.assertNotIn("<script>alert(1)</script>", share.text)
        self.assertIn('src="/api/audio/run_test.wav"', share.text)
        self.assertEqual(share.text.count('data-reply="'), 2)
        self.assertIn('data-reply="loved_hearing_this"', share.text)
        self.assertIn('data-reply="tell_me_more"', share.text)

        audio = self.client.get("/api/audio/run_test.wav")
        self.assertEqual(audio.status_code, 200)
        self.assertEqual(audio.headers["content-type"], "audio/wav")
        self.assertEqual(audio.content, audio_path.read_bytes())

        reply = self.client.post(
            "/api/reply",
            json={
                "interaction_id": interaction_id,
                "reply": "loved_hearing_this",
            },
        )
        updated_share = self.client.get(relay.json()["share_url"])
        self.assertEqual(reply.status_code, 200)
        self.assertIn("Reply received: I loved hearing this", updated_share.text)
        self.assertNotIn('data-reply="', updated_share.text)

    def test_share_link_rejects_unknown_or_missing_audio(self):
        unknown = self.client.get("/share/00000000000000000000000000000000")
        relay = self._post_relay()
        missing_audio = self.client.get(relay.json()["share_url"])

        self.assertEqual(unknown.status_code, 404)
        self.assertEqual(missing_audio.status_code, 404)

    def test_recorded_wav_upload_reaches_relay_with_wav_filename(self):
        wav_bytes = self._wav_bytes()
        with patch(
            "app.run_relay",
            return_value={
                "run_id": "run_test",
                "transcript": "hello",
                "translated_text": "नमस्ते",
                "audio_url": "/api/audio/run_test.wav",
                "target_language": "hi-IN",
                "speaker_gender": "Female",
            },
        ) as run_relay:
            response = self.client.post(
                "/api/relay",
                files={
                    "voice_note": (
                        "recorded-note.wav",
                        wav_bytes,
                        "audio/wav",
                    )
                },
                data={"target_language": "hi-IN"},
            )

        self.assertEqual(response.status_code, 200)
        self.assertEqual(run_relay.call_args.args[0], wav_bytes)
        self.assertEqual(
            run_relay.call_args.kwargs["input_filename"],
            "recorded-note.wav",
        )

    def test_recorder_converts_to_wav_and_keeps_upload_fallback(self):
        template = (Path(app.PROJECT_DIR) / "templates" / "index.html").read_text(
            encoding="utf-8"
        )
        javascript = (Path(app.PROJECT_DIR) / "static" / "app.js").read_text(
            encoding="utf-8"
        )

        self.assertIn('accept=".wav,audio/wav,audio/x-wav"', template)
        self.assertIn("new MediaRecorder(mediaStream)", javascript)
        self.assertIn('new Blob([buffer], { type: "audio/wav" })', javascript)
        self.assertIn(
            'formData.set("voice_note", recordedBlob, "recorded-note.wav")',
            javascript,
        )
        self.assertIn("URL.revokeObjectURL(recordingPreviewUrl)", javascript)
        self.assertIn("track.stop()", javascript)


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
