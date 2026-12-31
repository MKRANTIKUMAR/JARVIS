"""Run with python -m unittest discover -s tests -v. No desktop or network actions."""
import os
import tempfile
import threading
import unittest
from pathlib import Path
from unittest.mock import patch

import intent_parser
import main
import tools
import voice


class AssistantTest(unittest.TestCase):
    def mock(self, module, name, **kwargs):
        return self.enterContext(patch.object(module, name, **kwargs))

    def setUp(self):
        memory_dir = self.enterContext(tempfile.TemporaryDirectory())
        self.mock(main, "memory", new=main.ConversationMemory(Path(memory_dir) / "test.sqlite3"))
        for name in ("shutdown_requested", "voice_stop_event", "mode_changed"):
            self.mock(main, name, new=threading.Event())
        self.mock(main, "current_mode", new="voice")
        self.mock(main, "pending_move_source", new=None)
        self.mock(main, "pending_button", new=None)
        self.mock(main, "paused_task", new=None)
        self.mock(main, "_last_web_search_query", new="")
        self.say = self.mock(main, "jarvis_speak")
        self.listen = self.mock(main, "listen", return_value="no")
        self.parse = self.mock(main, "parse_intent", return_value=None)
        self.chat = self.mock(main.ollama, "chat", return_value={"message": {"content": "OK"}})
        self.web = self.mock(main, "web_search", return_value=[])
        self.weather = self.mock(main, "get_weather")
        self.open = self.mock(main, "open_application")
        self.close = self.mock(main, "close_application")
        self.mute = self.mock(main, "set_mute")
        self.volume = self.mock(main, "set_volume")
        self.brightness = self.mock(main, "change_brightness")
        self.screenshot = self.mock(main, "take_screenshot")
        self.power = self.mock(os, "system")
        self.lock = self.mock(main, "lock_computer")


class RoutingTests(AssistantTest):
    def setUp(self):
        super().setUp()
        self.find = self.mock(main, "find_file")
        self.search = self.mock(main, "search_files", return_value=[])

    def test_startup_switch_to_text_and_stop(self):
        def switch():
            main.switch_to_message()
            return None

        def messages():
            yield "check battery"
            main.stop_jarvis()
            yield "open Chrome"

        self.mock(main.threading, "Thread")
        self.mock(main, "get_voice_command", side_effect=switch)
        self.mock(main, "get_message_command", side_effect=messages())
        battery = self.mock(main, "get_battery_status", return_value="Battery at 80%")
        with patch("builtins.print"):
            main.main()
        battery.assert_called_once()
        self.open.assert_not_called()
        self.assertTrue(main.shutdown_requested.is_set())

    def test_web_topics_never_search_local_files(self):
        for command, topic in (("search for Python news", "Python news"),
                               ("find out about NVIDIA", "NVIDIA"),
                               ("search for reviews of example.com", "reviews of example.com"),
                               ("look up cricket score", "cricket score")):
            main.process_command(command)
            self.web.assert_called_with(topic, max_results=5)
        self.find.assert_not_called()
        self.search.assert_not_called()
        self.parse.assert_not_called()

    def test_named_files_never_go_to_web(self):
        for prefix in ("search", "search for", "find a file", "where is the file", "locate"):
            main.process_command(prefix + " Sets.py")
            self.find.assert_called_with("Sets.py")
        self.assertEqual(self.find.call_count, 5)
        self.web.assert_not_called()
        self.parse.assert_not_called()

    def test_general_questions_have_no_side_effects(self):
        for command in ("How do I train a model?", "What does commute mean?",
                        "What is the right way to mute?", "Explain binary search",
                        "How do I increase volume?", "Don't mute my computer"):
            main.process_command(command)
            self.chat.assert_called()
            self.chat.reset_mock()
        for mock in (self.mute, self.weather, self.web, self.parse, self.volume):
            mock.assert_not_called()

    def test_explicit_commands(self):
        main.process_command("Hey Jarvis, open Chrome")
        self.open.assert_called_once_with("chrome")
        main.process_command("mute")
        self.mute.assert_called_once_with(True)
        main.process_command("unmute the volume")
        self.mute.assert_called_with(False)
        main.process_command("Set volume to 40%")
        self.volume.assert_called_once_with(40)
        main.process_command("decrease brightness by 12 percent")
        self.brightness.assert_called_once_with(-12)
        main.process_command("take a screenshot")
        self.screenshot.assert_called_once()
        main.process_command("Will it rain in Delhi tomorrow?")
        self.weather.assert_called_once_with("delhi", day_offset=1)
        self.parse.assert_not_called()

    def test_context_uses_parser_and_source(self):
        self.parse.return_value = dict(intent="find_file", file_type=".py",
                                       time_reference="yesterday", source="Downloads")
        main.process_command("find the Python file I downloaded yesterday")
        self.search.assert_called_once_with(file_name=None, file_type=".py",
                                            time_reference="yesterday", source="Downloads",
                                            exact=False, max_results=10)
        self.web.assert_not_called()

    def test_no_web_fallback_for_private_query(self):
        main.process_command("search for the document I saved yesterday")
        self.parse.assert_called_once()
        self.web.assert_not_called()

    def test_cancelled_power_commands(self):
        for command in ("shutdown", "shut down", "restart", "restart my PC"):
            main.process_command(command)
        self.assertEqual(self.listen.call_count, 4)
        self.power.assert_not_called()

    def test_voice_punctuation(self):
        self.listen.return_value = "Hey Jarvis, Search Sets.py."
        main.process_command(main.get_voice_command())
        self.find.assert_called_once_with("Sets.py")
        self.web.assert_not_called()

    def test_stop_while_parser_runs(self):
        def delayed_intent(command):
            main.stop_jarvis()
            return dict(intent="open_application", app_name="chrome")
        self.parse.side_effect = delayed_intent
        main.process_command("I want you to open Chrome")
        self.open.assert_not_called()

    def test_stop_during_confirmation(self):
        def cancel(event):
            main.stop_jarvis()
            return "yes"
        self.listen.side_effect = cancel
        main.process_command("close Chrome")
        self.assertTrue(main.shutdown_requested.is_set())
        self.assertTrue(main.voice_stop_event.is_set())
        self.listen.assert_called_once()
        self.close.assert_not_called()
        self.assertFalse(main.process_command("open Chrome"))
        self.open.assert_not_called()

    def test_stop_does_not_restart_listening(self):
        def stop_on_silence(event):
            main.stop_jarvis()
            return None
        calls = []

        def listen(event):
            calls.append(True)
            return stop_on_silence(event) if len(calls) == 1 else "yes"
        self.listen.side_effect = listen
        self.assertFalse(main.ask_confirmation("Test"))
        self.listen.assert_called_once()

    def test_mode_change_cancels_question(self):
        def switch(event):
            main.switch_to_message()
            main.switch_to_voice()
            return "yes"
        self.listen.side_effect = switch
        main.process_command("restart")
        self.power.assert_not_called()

    def test_message_confirmation(self):
        main.switch_to_message()
        self.mock(main, "get_message_confirmation", return_value="y")
        main.process_command("close Google Chrome")
        self.close.assert_called_once_with("chrome")
        self.listen.assert_not_called()


class FileTests(AssistantTest):
    def setUp(self):
        super().setUp()
        self.home = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.enterContext(patch.dict(os.environ, {"USERPROFILE": str(self.home)}))
        self.desktop = self.home / "Desktop"
        self.downloads = self.home / "Downloads"
        self.docs = self.home / "Documents"
        for folder in (self.desktop, self.downloads, self.docs):
            folder.mkdir()
        self.mock(tools, "locations", return_value={
            "desktop": self.desktop, "downloads": self.downloads, "documents": self.docs})
        self.listen.return_value = "Hey Jarvis, yes."
        self.source = self.downloads / "Sets.py"
        self.source.write_text("download")

    def test_source_is_binding(self):
        other = self.desktop / "Sets.py"
        other.write_text("desktop")
        main.process_command("move Sets.py from Downloads to Documents")
        self.assertEqual((self.docs / "Sets.py").read_text(), "download")
        self.assertEqual(other.read_text(), "desktop")
        self.assertFalse(self.source.exists())

    def test_move_aliases(self):
        for verb, prep in (("send", "to"), ("take", "to"), ("put", "in"), ("cut", "to")):
            main.process_command(f"{verb} file Sets.py {prep} Desktop")
            target = self.desktop / "Sets.py"
            self.assertEqual(target.read_text(), "download")
            target.rename(self.source)
        self.parse.assert_not_called()

    def test_two_turn_move_preserves_source(self):
        (self.desktop / "Sets.py").write_text("desktop")
        main.process_command("move Sets.py from Downloads")
        main.process_command("to Documents")
        self.assertEqual((self.docs / "Sets.py").read_text(), "download")

    def test_ambiguous_names_never_modify(self):
        other = self.desktop / "Sets.py"
        other.write_text("desktop")
        for cmd in ("delete Sets.py", "rename Sets.py to Foo.py",
                    "copy Sets.py to Documents", "move Sets.py to Documents"):
            main.process_command(cmd)
        self.listen.assert_not_called()
        self.assertTrue(self.source.exists() and other.exists())
        self.assertEqual(list(self.docs.iterdir()), [])

    def test_missing_path_cannot_select_another_copy(self):
        missing = self.desktop / "Sets.py"
        self.assertIsNone(tools.find_file(str(missing)))
        main.process_command(f'delete "{missing}"')
        main.process_command("delete Sets.py from Desktop")
        self.listen.assert_not_called()
        self.assertTrue(self.source.exists())

    def test_parser_source_is_binding(self):
        other = self.desktop / "Sets.py"
        other.write_text("desktop")
        main.execute_parsed_intent(dict(intent="copy_file", file_name="Sets.py",
                                        source="Downloads", destination="Documents"), "")
        self.assertEqual((self.docs / "Sets.py").read_text(), "download")

    def test_existing_destinations_survive(self):
        target = self.docs / "Sets.py"
        target.write_text("original")
        main.process_command("copy Sets.py to Documents")
        self.listen.assert_not_called()
        for action in (tools.copy_file, tools.move_file):
            self.assertIn("already exists", action(str(self.source), str(self.docs)))
            self.assertEqual(target.read_text(), "original")
            self.assertTrue(self.source.exists())

    def test_explicit_path_rename_preserves_case(self):
        main.process_command(f'rename "{self.source}" to MyExample.py')
        self.assertIn("MyExample.py", os.listdir(self.downloads))
        self.assertFalse(self.source.exists())

    def test_cancelled_delete(self):
        self.listen.return_value = "no"
        main.process_command("delete Sets.py")
        self.listen.assert_called_once()
        self.assertTrue(self.source.exists())

    def test_stop_during_delete(self):
        def interrupt(event):
            main.stop_jarvis()
            return "yes"
        self.listen.side_effect = interrupt
        main.process_command("delete Sets.py")
        self.listen.assert_called_once()
        self.assertTrue(self.source.exists())

    def test_rename_cannot_move_file(self):
        tools.rename_file(str(self.source), str(self.docs / "Elsewhere.py"))
        self.assertTrue(self.source.exists())
        self.assertEqual(list(self.docs.iterdir()), [])

    def test_contextual_move_rejects_multiple_matches(self):
        (self.downloads / "Other.py").write_text("second file")
        self.parse.return_value = dict(intent="find_and_move_file", file_type=".py",
                                       source="Downloads", destination="Desktop")
        main.process_command("find the Python file I downloaded yesterday and move it to Desktop")
        self.listen.assert_not_called()
        self.assertEqual(list(self.desktop.iterdir()), [])

    def test_case_preserved_when_creating_folder(self):
        main.process_command("create a folder named MyProject on Desktop")
        self.assertIn("MyProject", os.listdir(self.desktop))

    def test_search_selects_newest_before_limiting(self):
        old = self.desktop / "old.py"
        old.write_text("older")
        self.mock(os.path, "getctime", side_effect=lambda path: 1 if Path(path) == old else 2)
        results = tools.search_files(file_type=".py", max_results=1)
        self.assertEqual(Path(results[0]["path"]), self.source)


class ComponentTests(unittest.TestCase):
    def test_start_menu_exact_name_wins(self):
        with patch.object(tools.subprocess, "run") as runner:
            runner.return_value.returncode = 0
            runner.return_value.stdout = '[{"Name":"Zoom Tools"},{"Name":"Zoom"}]'
            self.assertEqual(tools.find_start_menu_app("Zoom")["Name"], "Zoom")
            runner.return_value.stdout = '[{"Name":"Zoom Tools"},{"Name":"Zoom Workplace"}]'
            self.assertIsNone(tools.find_start_menu_app("Zoom"))

    def test_exact_process_matching(self):
        with patch.object(tools, "_get_running_processes", return_value=[
                {"name": "Code.exe", "pid": 1}, {"name": "CodeHelper.exe", "pid": 2},
                {"name": "Decode.exe", "pid": 3}]), patch.object(tools.psutil, "Process") as proc:
            proc.return_value.name.return_value = "Code.exe"
            tools.close_application("VS Code")
            proc.assert_called_once_with(1)
            proc.return_value.terminate.assert_called_once()
            tools.close_application("Cod")
            proc.assert_called_once()

    def test_parser_types(self):
        for data in ({"intent": []}, {"intent": "delete_file", "file_name": ["file"]},
                     {"intent": "set_volume", "percent": True}, {"intent": "invented"}):
            self.assertIsNone(intent_parser._validate_intent(data))

    def test_silence_skips_model(self):
        with patch.object(voice, "record_audio", return_value=voice.np.zeros(16000)), \
                patch.object(voice, "get_whisper_model") as model:
            self.assertIsNone(voice.listen(debug=False))
            model.assert_not_called()
