"""Use simulated windows only. No desktop, network, or live model needed."""
import threading
import unittest
from unittest.mock import Mock, patch

import desktop_tasks as tasks
import main
from tests.test_jarvis import AssistantTest
from windows_access import Control, DesktopError, View, Window, WindowsDesktop


APP = Window(23, 41, "notepad")
SAVE = Control("Save", "Button", (1,))
DOC = Control("Editor", "Document", (2,))
VIEW = View(APP, "Example", (SAVE, DOC))


class DesktopTests(AssistantTest):
    def setUp(self):
        super().setUp()
        self.mock(main, "desktop_cancelled", new=threading.Event())
        self.mock(main, "desktop_active", new=threading.Event())
        self.gui = self.mock(tasks, "WindowsDesktop").return_value
        self.gui.select.return_value = APP
        self.gui.observe.return_value = VIEW
        self.mock(tasks.time, "sleep")
        self.local = self.mock(tasks, "local_reply")
        self.listen.return_value = "Hey Jarvis, yes"

    def test_message_mode_screen_search_and_failure_report(self):
        main.switch_to_message()
        # Paste the actual CMD inputs, including the mismatched double quotes.
        keys = iter('whats on my screen\ryes\r“Open Chrome and search for Python tutorials"\ryes\rnot opened\r')
        self.mock(main.msvcrt, "kbhit", return_value=True)
        self.mock(main.msvcrt, "getwch", side_effect=keys)
        self.gui.screenshot.return_value = b"one image"
        self.local.return_value = "A document."
        self.mock(tasks, "browser_path", return_value="chrome.exe")
        launch = self.mock(tasks.subprocess, "Popen")

        main.process_command(main.get_message_command())
        self.gui.screenshot.assert_called_once()
        self.say.assert_called_with("A document.")
        self.gui.reset_mock()
        main.process_command(main.get_message_command())
        launch.assert_called_once_with(["chrome.exe", "https://www.google.com/search?q=Python+tutorials"])
        self.gui.wait_for_app.assert_called_once_with("chrome")
        # Focus CMD for approval, then leave the browser visible.
        self.gui.prompt_focus.assert_called_once()
        main.process_command(main.get_message_command())
        self.assertIn("retry", self.say.call_args.args[0].lower())
        launch.assert_called_once()
        self.chat.assert_not_called()
        self.open.assert_not_called()
        self.web.assert_not_called()
        self.parse.assert_not_called()
        self.assertFalse(main.memory.path.exists())

    def test_screen_question_variants_require_permission(self):
        main.switch_to_message()
        confirm = self.mock(main, "get_message_confirmation", return_value="no")
        for question in ("whats on my screen", "What’s on my screen?", "what is on my screen",
                         "Can you tell me what's on my screen?", "“What's on my screen?”"):
            with self.subTest(question=question):
                main.process_command(question)
                confirm.assert_called_once()
                confirm.reset_mock()
        self.gui.screenshot.assert_not_called()
        self.local.assert_not_called()
        self.chat.assert_not_called()

    def test_outer_quotes_preserve_search_text_and_inner_quotes(self):
        body = 'Open Chrome and search for "Python and click" tutorials'
        for text in (f'"{body}"', f'“{body}”', f'“{body}"', f'‘{body}’', f'"Please {body}".'):
            with self.subTest(text=text):
                self.assertEqual(tasks.request(text), ("steps", body))
        self.assertIsNone(tasks.request('What does "Open Chrome and search for Python" mean?'))
        self.assertEqual(tasks.request('type "Hello"'), ("steps", 'type "Hello"'))

    def test_declining_quoted_search_never_launches(self):
        self.listen.return_value = "no"
        launch = self.mock(tasks.subprocess, "Popen")
        main.process_command('“Open Chrome and search for Python tutorials”')
        self.listen.assert_called_once()
        launch.assert_not_called()
        self.open.assert_not_called()
        self.chat.assert_not_called()

    def test_browser_errors_do_not_claim_success(self):
        self.mock(tasks, "browser_path", return_value="chrome.exe")
        launch = self.mock(tasks.subprocess, "Popen", side_effect=OSError())
        main.process_command('Open Chrome and search for Python tutorials')
        self.assertIn("couldn't start", self.say.call_args.args[0])
        self.gui.wait_for_app.assert_not_called()
        launch.side_effect = None
        self.gui.wait_for_app.side_effect = DesktopError("Browser did not come to the front.")
        main.process_command('Open Chrome and search for Python tutorials')
        self.say.assert_called_with("Browser did not come to the front.")
        self.chat.assert_not_called()

    def test_open_failure_does_not_guess_or_replay_a_command(self):
        for report in ("not opened", "Still not opened.", "It didn't open", "Chrome didn’t open!",
                       "it is not opening", "nothing opened"):
            with self.subTest(report=report):
                main.process_command(report)
                self.assertIn("retry", self.say.call_args.args[0].lower())
        self.open.assert_not_called()
        self.chat.assert_not_called()
        self.gui.select.assert_not_called()
        main.process_command("Why isn't Chrome opening?")
        self.chat.assert_called_once()

    def test_visual_question_is_local_and_transient(self):
        self.gui.screenshot.return_value = b"fake image"
        self.local.return_value = "An example error."
        main.process_command("Look at my screen and explain this error")
        self.local.assert_called_once()
        self.assertEqual(self.local.call_args.args[0], tasks.VISION_MODEL)
        self.assertIn("explain this error", self.local.call_args.args[1])
        self.assertEqual(self.local.call_args.kwargs["image"], b"fake image")
        self.say.assert_called_with("An example error.")
        self.assertFalse(main.memory.path.exists())
        self.web.assert_not_called()
        self.gui.apply.assert_not_called()

    def test_no_capture_without_permission(self):
        self.listen.return_value = "no"
        main.process_command("What's on my screen?")
        self.gui.screenshot.assert_not_called()
        self.local.assert_not_called()

    def test_list_controls_uses_no_model_or_capture(self):
        main.process_command("List controls")
        self.assertIn("Button: Save", self.say.call_args.args[0])
        self.gui.screenshot.assert_not_called()
        self.local.assert_not_called()

    def test_explicit_steps_preserve_case_and_quotes(self):
        main.process_command('Open Notepad and type "Hello and click Save" then click Save')
        self.open.assert_called_once_with("Notepad")
        self.assertEqual(self.gui.apply.call_count, 2)
        self.assertEqual(self.gui.apply.call_args_list[0].args, (VIEW, "type", DOC, "Hello and click Save"))
        self.gui.apply.assert_called_with(VIEW, "click", SAVE, "")
        self.assertEqual(self.listen.call_count, 3)
        self.local.assert_not_called()

    def test_duplicate_control_stops(self):
        self.gui.observe.return_value = View(APP, "Example", (SAVE, Control("Save", "Button", (11,))))
        main.process_command("Click Save")
        self.gui.apply.assert_not_called()
        self.web.assert_not_called()

    def test_pause_and_correct_by_voice(self):
        self.listen.side_effect = ["Hey Jarvis, instead type Hello", "Hey Jarvis, yes"]
        main.process_command("Click Save")
        self.gui.apply.assert_called_once_with(VIEW, "type", DOC, "Hello")

    def test_f8_stops_only_this_task(self):
        def interrupt(event):
            main.stop_desktop_task()
            return "Hey Jarvis, yes"
        self.listen.side_effect = interrupt
        main.process_command("Click Save")
        self.gui.apply.assert_not_called()
        self.assertFalse(main.shutdown_requested.is_set())
        self.assertFalse(main.voice_stop_event.is_set())
        main.process_command("open chrome")
        self.open.assert_called_once_with("chrome")

    def test_planner_uses_fresh_view_after_step(self):
        self.gui.observe.side_effect = [VIEW, View(APP, "Saved", (DOC,))]
        self.local.side_effect = ['{"action":"click","label":"Save"}', '{"action":"done"}']
        main.process_command("Computer task, save this")
        self.gui.apply.assert_called_once_with(VIEW, "click", SAVE, "")
        self.assertEqual(self.local.call_count, 2)
        self.assertIn("Saved", self.local.call_args.args[1])
        self.assertEqual(self.listen.call_count, 2)

    def test_model_cannot_type_invented_text(self):
        self.local.return_value = '{"action":"type","label":"Editor","value":"unauthorized"}'
        main.process_command("Computer task, type greeting")
        self.gui.apply.assert_not_called()

    def test_model_cannot_call_arbitrary_tool(self):
        self.local.return_value = '{"action":"delete_file","value":"notes.txt"}'
        main.process_command("Computer task, find Save")
        self.gui.apply.assert_not_called()
        self.power.assert_not_called()

    def test_unchanged_view_stops_model_loop(self):
        self.local.return_value = '{"action":"click","label":"Save"}'
        main.process_command("Computer task, save this")
        self.assertEqual(self.gui.apply.call_count, 1)
        self.assertIn("couldn't verify", self.say.call_args.args[0])

    def test_browser_search_is_encoded_and_confirmed(self):
        with patch.object(tasks, "browser_path", return_value="browser.exe"), \
                patch.object(tasks.subprocess, "Popen") as launch:
            main.process_command("Open Chrome and search for tea & coffee")
            launch.assert_called_once_with(["browser.exe", "https://www.google.com/search?q=tea+%26+coffee"])
            self.gui.wait_for_app.assert_called_once_with("chrome")
            self.listen.assert_called_once()

    def test_search_without_for_preserves_quoted_query(self):
        self.mock(tasks, "browser_path", return_value="chrome.exe")
        launch = self.mock(tasks.subprocess, "Popen")
        main.process_command('“Open Chrome and search "Python and click" tutorials”')
        launch.assert_called_once_with([
            "chrome.exe", "https://www.google.com/search?q=%22Python+and+click%22+tutorials"])
        self.listen.assert_called_once()
        self.gui.apply.assert_not_called()

    def test_smart_quotes_do_not_turn_search_terms_into_actions(self):
        query = 'search for “Python and click Save”'
        self.assertEqual(tasks._split_steps(query + " then scroll down"), [query, "scroll down"])

    def test_missing_search_query_does_not_open_a_browser(self):
        launch = self.mock(tasks.subprocess, "Popen")
        main.process_command("Open Chrome and search for")
        launch.assert_not_called()
        self.assertIn("what you want to search for", self.say.call_args.args[0])

    def test_declined_website_does_not_launch(self):
        self.listen.return_value = "no"
        with patch.object(tasks.subprocess, "Popen") as launch:
            main.process_command("Open Edge and go to example.com")
            launch.assert_not_called()

    def test_browser_follow_up_approves_the_link_separately(self):
        link = Control("Python basics", "Hyperlink", (4,))
        results = View(Window(42, 31, "chrome"), "Search", (SAVE, link))
        self.gui.observe.return_value = results
        self.local.return_value = '{"action":"click","label":"Python basics"}'
        with patch.object(tasks, "browser_path", return_value="browser.exe"), \
                patch.object(tasks.subprocess, "Popen") as launch:
            main.process_command("open Chrome, search for Python and open the first result")
            launch.assert_called_once_with(["browser.exe", "https://www.google.com/search?q=Python"])
        self.gui.apply.assert_called_once_with(results, "click", link, "")
        self.assertEqual(self.listen.call_count, 3)

    def test_reject_unsupported_chain_before_open(self):
        main.process_command('open Notepad and type Hello then save as file.exe')
        self.open.assert_not_called()
        self.gui.apply.assert_not_called()

    def test_mode_change_after_approval_stops(self):
        def change(event):
            main.switch_to_message()
            return "Hey Jarvis, yes"
        self.listen.side_effect = change
        main.process_command("scroll down")
        self.gui.apply.assert_not_called()


class GuardTests(unittest.TestCase):
    def test_vision_uses_a_longer_response_limit_and_reports_exhaustion(self):
        with patch.object(tasks.ollama, "Client") as client:
            chat = client.return_value.__enter__.return_value.chat
            chat.return_value = {"message": {"content": ""}, "done_reason": "length"}
            with self.assertRaisesRegex(DesktopError, "response limit"):
                tasks.describe_image("whats on my screen", b"test image")
            request = chat.call_args.kwargs
            self.assertIn("describe this screenshot", request["messages"][0]["content"].lower())
            self.assertEqual(request["messages"][0]["images"], [b"test image"])
            tasks.local_reply("qwen3:4b", "plan", structured=True)
            self.assertEqual(chat.call_args.kwargs["options"]["temperature"], 0)
            self.assertGreater(request["options"]["repeat_penalty"], 1)
            self.assertGreater(request["options"]["num_predict"], chat.call_args.kwargs["options"]["num_predict"])

    def test_reject_dangerous_address(self):
        for url in ("file:///test", "http://a.b", "https://name:secret@a.b", "a.b\nhello"):
            with self.assertRaises(DesktopError):
                tasks._web_url(url)

    def test_password_control_excluded(self):
        node = Mock(CurrentControlType=1, CurrentIsOffscreen=False, CurrentIsPassword=True)
        desktop = WindowsDesktop.__new__(WindowsDesktop)
        desktop.roles = {1: "Edit"}
        self.assertIsNone(desktop._control(node))

    def test_no_click_on_replaced_control(self):
        desktop = WindowsDesktop.__new__(WindowsDesktop)
        desktop.focus = Mock()
        desktop._elements = lambda: [(Control("Save", "Button", (999,)), Mock())]
        with patch("windows_access.win32gui.GetWindowText", return_value="Example"):
            with self.assertRaisesRegex(DesktopError, "changed"):
                desktop.apply(VIEW, "click", SAVE, "")
