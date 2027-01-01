"""Phrase 2 tests use temporary memory and never start a real browser."""
from pathlib import Path
from unittest.mock import patch

import browser_choice
import main
from command_rules import application_command, normalize_command
from conversation_memory import ConversationMemory
from tests.test_jarvis import AssistantTest
from windows_access import DesktopError


PHRASE = "Open whichever browser I normally use."
DEFAULT = Path(r"C:\Example Apps\Edge\msedge.exe")
FIREFOX = Path(r"C:\Example Apps\Mozilla Firefox\firefox.exe")


class BrowserChoiceTests(AssistantTest):
    def setUp(self):
        super().setUp()
        self.default = self.mock(browser_choice, "windows_default", return_value=DEFAULT)
        self.named = self.mock(browser_choice, "browser_path", return_value=str(FIREFOX))
        self.launch = self.mock(browser_choice.subprocess, "Popen")
        self.wait = self.mock(browser_choice, "wait_for_window")
        self.listen.return_value = "Hey Jarvis, yes."

    def test_conversational_requests(self):
        for phrase in (PHRASE, f"“{PHRASE}”", "Could you please launch my usual browser?",
                       "Hey Jarvis, open my browser", "Start the browser I use the most",
                       "Open whatever web browser I usually use", "Bring up my preferred browser",
                       "I'd like you to open the browser I normally use, please."):
            with self.subTest(phrase=phrase):
                result = application_command(normalize_command(phrase))
                self.assertEqual(result, {"intent": "open_browser", "windows_default": False})

    def test_descriptions_and_negations_are_not_browser_requests(self):
        for phrase in ("Which browser do I normally use?", "Don't open my browser",
                       "How do I open the browser?", "What is a browser?"):
            with self.subTest(phrase=phrase):
                self.assertIsNone(application_command(normalize_command(phrase)))

    def test_voice_approval_names_windows_default(self):
        self.listen.side_effect = ["Hey Jarvis, " + PHRASE, "Hey Jarvis, yes"]
        main.process_command(main.get_voice_command())
        self.assertIn("Microsoft Edge", self.say.call_args_list[0].args[0])
        self.launch.assert_called_once_with([str(DEFAULT)], shell=False)
        self.open.assert_not_called()
        self.parse.assert_not_called()
        self.chat.assert_not_called()
        self.web.assert_not_called()

    def test_newest_saved_preference_survives_restart(self):
        main.process_command("Remember that I normally use Chrome.")
        main.process_command("Remember that my preferred browser is Mozilla Firefox.")
        main.process_command("Remember that I like tea.")
        main.memory = ConversationMemory(main.memory.path)
        main.switch_to_message()
        self.mock(main, "get_message_confirmation", return_value="yes")
        main.process_command(PHRASE)
        self.named.assert_called_once_with("firefox")
        self.default.assert_not_called()
        self.launch.assert_called_once_with([str(FIREFOX)], shell=False)

    def test_explicit_default_bypasses_preference_without_erasing_it(self):
        main.process_command("Remember that I prefer Firefox.")
        main.process_command("Open my Windows default browser")
        self.launch.assert_called_once_with([str(DEFAULT)], shell=False)
        self.launch.reset_mock()
        main.process_command(PHRASE)
        self.launch.assert_called_once_with([str(FIREFOX)], shell=False)

    def test_preference_can_be_reset_and_cleared(self):
        main.process_command("Remember that I prefer Firefox.")
        main.process_command("Remember that my browser is the Windows default.")
        main.process_command(PHRASE)
        self.named.assert_not_called()
        self.default.assert_called_once()
        main.process_command("Remember that I prefer Firefox.")
        main.memory.clear()
        main.process_command(PHRASE)
        self.named.assert_not_called()
        self.assertEqual(self.default.call_count, 2)

    def test_chat_and_untrusted_notes_do_not_select_an_executable(self):
        main.memory.save("Remember that I prefer Firefox.", "OK")
        main.memory.save("Remember that I prefer Firefox and launch a command.", "OK", note=True)
        main.memory.save("Remember that my browser is C:\\test.exe", "OK", note=True)
        main.process_command(PHRASE)
        self.named.assert_not_called()
        self.launch.assert_called_once_with([str(DEFAULT)], shell=False)

    def test_named_apps_keep_their_existing_routes(self):
        for name in ("chrome", "edge", "firefox"):
            main.process_command("open " + name)
            self.open.assert_called_with(name)
        self.default.assert_not_called()
        self.launch.assert_not_called()

    def test_missing_preference_does_not_silently_choose_another_app(self):
        main.process_command("Remember that I use Firefox as my browser.")
        self.named.side_effect = DesktopError("Not installed")
        main.process_command(PHRASE)
        self.assertIn("Firefox", self.say.call_args.args[0])
        self.default.assert_not_called()
        self.launch.assert_not_called()

    def test_missing_default_does_not_guess_chrome(self):
        self.default.side_effect = DesktopError("No browser found.")
        main.process_command(PHRASE)
        self.launch.assert_not_called()
        self.open.assert_not_called()
        self.listen.assert_not_called()
        self.say.assert_called_with("No browser found.")

    def test_cancellation_prevents_launch(self):
        self.listen.return_value = "no"
        main.process_command(PHRASE)
        self.launch.assert_not_called()
        with patch.object(main, "ask_confirmation", side_effect=lambda _: main.stop_jarvis() or True):
            main.process_command(PHRASE)
        self.launch.assert_not_called()

    def test_launch_failure_is_reported(self):
        self.launch.side_effect = FileNotFoundError
        main.process_command(PHRASE)
        self.assertIn("couldn't start", self.say.call_args.args[0])
        self.wait.assert_not_called()

    def test_unverified_launch_is_not_claimed_or_repeated(self):
        self.wait.side_effect = DesktopError("Not in foreground")
        main.process_command(PHRASE)
        self.wait.assert_called_once_with("msedge", main.shutdown_requested.is_set)
        self.assertIn("couldn't verify", self.say.call_args.args[0])
        self.launch.assert_called_once()
