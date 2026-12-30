"""Exercise the voice entry point without a microphone or desktop actions."""
from types import SimpleNamespace
from unittest.mock import patch

import config
import main
import tools
import voice
from tests.test_jarvis import AssistantTest


class WakeTests(AssistantTest):
    def test_background_speech_is_silent_and_discarded(self):
        for text in (None, "", "open Chrome", "Jarvis, shut down", "hey",
                     "She said hey Jarvis, open Chrome", "Hey Jarvison, restart",
                     "Hey Jarvis123", "Hello Jarvis", "remember that this is private"):
            with self.subTest(text=text), patch("builtins.print") as output:
                self.listen.return_value = text
                self.assertIsNone(main.get_voice_command())
                output.assert_not_called()
        self.say.assert_not_called()
        self.chat.assert_not_called()
        self.assertFalse(main.memory.path.exists())

    def test_one_command_per_wake(self):
        self.listen.side_effect = ["Hey, JARVIS! Open Chrome.", "open Chrome"]
        main.process_command(main.get_voice_command())
        self.open.assert_called_once_with("chrome")
        self.assertIsNone(main.get_voice_command())
        self.assertEqual(self.listen.call_count, 2)

    def test_wake_then_command(self):
        self.listen.side_effect = ["Hey Jarvis.", "Find Sets.py.", "check battery"]
        self.assertEqual(main.get_voice_command(), "Find Sets.py")
        self.say.assert_called_once_with("Yes?")
        self.listen.assert_called_with(main.voice_stop_event, speech_timeout=5.0)
        self.assertIsNone(main.get_voice_command())

    def test_wake_then_silence_expires(self):
        self.listen.side_effect = ["Hey Jarvis", None, "restart"]
        self.assertIsNone(main.get_voice_command())
        self.assertIsNone(main.get_voice_command())
        self.say.assert_called_once_with("Yes?")

    def test_repeated_wake_does_not_extend_followup(self):
        self.listen.side_effect = ["Hey Jarvis", "Hey Jarvis!", "open Chrome"]
        self.assertIsNone(main.get_voice_command())
        self.assertIsNone(main.get_voice_command())

    def test_stop_while_waiting(self):
        def interrupt(event, **kwargs):
            if kwargs:
                main.stop_jarvis()
                return "open Chrome"
            return "Hey Jarvis"

        self.listen.side_effect = interrupt
        self.assertIsNone(main.get_voice_command())
        self.assertTrue(main.shutdown_requested.is_set())

    def test_switching_modes_discards_inflight_command(self):
        def switch(event):
            main.switch_to_message()
            main.switch_to_voice()
            return "Hey Jarvis, open Chrome"

        self.listen.side_effect = switch
        self.assertIsNone(main.get_voice_command())
        self.say.assert_not_called()

    def test_voice_confirmation_requires_wake(self):
        self.listen.side_effect = ["yes", "Hey Jarvis, yes."]
        main.process_command("close chrome")
        self.close.assert_not_called()
        main.process_command("close chrome")
        self.close.assert_called_once_with("chrome")

    def test_message_mode_unchanged(self):
        main.switch_to_message()
        main.process_command("open Chrome")
        self.open.assert_called_once_with("chrome")
        self.listen.assert_not_called()

    def test_transcription_does_not_print_ambient_speech(self):
        with patch.object(voice, "get_whisper_model") as model, \
                patch.object(voice, "record_audio", return_value=voice.np.ones(16000)), \
                patch("builtins.print") as output:
            model.return_value.transcribe.return_value = ([SimpleNamespace(text="private")], None)
            self.assertEqual(voice.listen(), "private")
            output.assert_not_called()

    def test_database_is_local_and_excluded_from_actions(self):
        self.assertEqual(config.MEMORY_PATH, config.BASE_DIR / "conversations.sqlite3")
        main.memory.initialize()
        path = main.memory.path
        self.assertTrue(path.is_file())
        with patch.object(tools, "MEMORY_PATH", path):
            self.assertIsNone(tools.find_file(str(path)))
            self.assertEqual(tools.search_files(file_name=str(path), exact=True), [])
            self.assertTrue(tools._is_chat_database(str(path) + "-wal"))
