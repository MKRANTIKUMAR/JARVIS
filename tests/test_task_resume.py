"""Phrase 3 uses only simulated windows, replies and local model output."""
from dataclasses import replace
from unittest.mock import call, patch

import desktop_tasks as tasks
import main
from task_resume import task_request
from tests.test_desktop import APP, DOC, SAVE, VIEW
from tests.test_jarvis import AssistantTest
from windows_access import Control, DesktopError, View, Window


PHRASE = "Go back to what we were doing."
YES = "Hey Jarvis, yes."


class ResumeTests(AssistantTest):
    def setUp(self):
        super().setUp()
        self.gui = self.mock(tasks, "WindowsDesktop").return_value
        self.gui.select.return_value = APP
        self.gui.observe.return_value = VIEW
        self.mock(tasks.time, "sleep")
        self.local = self.mock(tasks, "local_reply")
        self.listen.return_value = YES

    def pause(self):
        self.listen.return_value = "no"
        main.process_command("Click Save")
        self.assertIsNotNone(main.paused_task)
        self.listen.return_value = YES
        self.gui.reset_mock()
        self.say.reset_mock()
        self.listen.reset_mock()

    def test_conversational_variations(self):
        for text in (PHRASE, f'“{PHRASE}"', "Could you please resume our last task?",
                     "Let's pick up where we left off.", "Can we get back to what I was working on?",
                     "Hey Jarvis, continue from where we stopped", "Resume it, please.",
                     "Continue the previous task", "Take me back to where we paused."):
            with self.subTest(text=text):
                self.assertEqual(task_request(main.normalize_command(text)), "resume")
        for text in ("Don't resume it", "What does go back to what we were doing mean?",
                     "Remember that I said resume", "Continue writing this story",
                     "Resume and click Delete", "Go back", "How do I resume the task?"):
            with self.subTest(text=text):
                self.assertIsNone(task_request(main.normalize_command(text)))

    def test_no_task_never_replays_saved_examples(self):
        main.memory.save("Click Save", "Example")
        main.memory.save("Remember that I said open Chrome", "OK", note=True)
        main.process_command(PHRASE)
        self.assertIn("don't have", self.say.call_args.args[0])
        self.listen.assert_not_called()
        self.chat.assert_not_called()
        self.parse.assert_not_called()
        self.web.assert_not_called()
        self.open.assert_not_called()
        self.gui.select.assert_not_called()

    def test_f8_then_voice_resume_never_reopens_or_retypes(self):
        def interrupt(event):
            if self.listen.call_count == 3:
                main.stop_desktop_task()
            return YES
        self.listen.side_effect = interrupt
        main.process_command('Open Notepad and type "Hello" then click Save')
        self.gui.apply.assert_called_once_with(VIEW, "type", DOC, "Hello")
        self.assertNotIn("Hello", repr(main.paused_task))
        self.say.reset_mock()
        self.listen.side_effect = ["Hey Jarvis, " + PHRASE, YES, YES]
        main.process_command(main.get_voice_command())
        summary = self.say.call_args_list[0].args[0]
        for part in ("notepad", "typing text", "step 2 of 2", "click Save", "Resume"):
            self.assertIn(part, summary)
        self.assertNotIn("Hello", summary)
        self.assertIn("Click Save in notepad", self.say.call_args_list[1].args[0])
        self.open.assert_called_once_with("Notepad")
        self.assertEqual(self.gui.apply.call_args_list, [
            call(VIEW, "type", DOC, "Hello"), call(VIEW, "click", SAVE, "")])
        self.assertIsNone(main.paused_task)
        self.assertFalse(main.memory.path.exists())
        main.process_command(PHRASE)
        self.assertEqual(self.gui.apply.call_count, 2)

    def test_recap_then_typed_followup(self):
        self.pause()
        main.switch_to_message()
        reply = self.mock(main, "get_message_confirmation", return_value="yes")
        main.process_command("Where did we leave off?")
        self.assertIn("Click Save", self.say.call_args.args[0])
        reply.assert_not_called()
        self.gui.observe.assert_not_called()
        main.process_command("continue")
        self.assertEqual(reply.call_count, 2)
        self.gui.apply.assert_called_once_with(VIEW, "click", SAVE, "")

    def test_practice_form_pauses_before_save_and_resumes_once(self):
        note = Control("Note", "Edit", (20,))
        save = Control("Save draft", "Button", (21,))
        view = View(Window(101, 22, "chrome"), "Practice form", (note, save))
        self.gui.select.return_value = view.window
        self.gui.observe.return_value = view
        main.switch_to_message()
        def replies():
            yield "y"
            main.stop_desktop_task()
            yield "no"
            yield "y"
            yield "y"
        self.mock(main, "get_message_confirmation", side_effect=replies())
        main.process_command('Type “Hello Jarvis” into Note then click Save draft')
        self.gui.apply.assert_called_once_with(view, "type", note, "Hello Jarvis")
        main.process_command("Where did we leave off?")
        self.assertIn("Save draft", self.say.call_args.args[0])
        main.process_command(PHRASE)
        self.assertEqual(self.gui.apply.call_args_list, [
            call(view, "type", note, "Hello Jarvis"), call(view, "click", save, "")])
        self.assertIsNone(main.paused_task)
        self.chat.assert_not_called()

    def test_declining_resume_or_unaddressed_yes_prevents_observation(self):
        self.pause()
        for reply in ("no", "yes"):
            self.listen.return_value = reply
            main.process_command(PHRASE)
            self.assertIsNotNone(main.paused_task)
        self.gui.select.assert_not_called()
        self.gui.observe.assert_not_called()
        self.gui.apply.assert_not_called()

    def test_resume_permission_is_not_action_permission(self):
        self.pause()
        self.listen.side_effect = [YES, "no"]
        main.process_command(PHRASE)
        self.gui.observe.assert_called_once()
        self.gui.apply.assert_not_called()
        self.assertIsNotNone(main.paused_task)

    def test_interrupting_resume_does_not_send_input(self):
        self.pause()
        for interrupt in (main.stop_desktop_task, main.switch_to_message, main.stop_jarvis):
            with self.subTest(interrupt=interrupt):
                self.listen.side_effect = lambda event: interrupt() or YES
                main.process_command(PHRASE)
                self.gui.select.assert_not_called()
                self.gui.apply.assert_not_called()
                main.switch_to_voice()
        self.assertTrue(main.shutdown_requested.is_set())
        self.assertIsNone(main.paused_task)

    def test_different_window_title_or_control_is_not_used(self):
        self.pause()
        for view in (replace(VIEW, window=replace(APP, pid=99)), replace(VIEW, title="Other"),
                     replace(VIEW, controls=(replace(SAVE, runtime_id=(90,)),)),
                     replace(VIEW, controls=(SAVE, replace(SAVE, runtime_id=(3,))))):
            with self.subTest(view=view):
                self.gui.select.return_value = view.window
                self.gui.observe.return_value = view
                main.process_command(PHRASE)
                self.gui.apply.assert_not_called()
                self.assertIsNotNone(main.paused_task)

    def test_windows_error_after_input_is_not_retried(self):
        self.gui.apply.side_effect = DesktopError("Could not verify input")
        main.process_command("Click Save")
        main.process_command(PHRASE)
        self.gui.apply.assert_called_once()
        self.assertIsNone(main.paused_task)

    def test_correction_supersedes_paused_task(self):
        self.pause()
        self.listen.side_effect = ["Hey Jarvis, instead type Hi", YES]
        main.process_command(PHRASE)
        self.gui.apply.assert_called_once_with(VIEW, "type", DOC, "Hi")
        self.assertIsNone(main.paused_task)

    def test_clear_memory_forgets_the_task_only_after_approval(self):
        self.pause()
        self.listen.side_effect = ["no", YES]
        main.process_command("clear memory")
        self.assertIsNotNone(main.paused_task)
        main.process_command("clear memory")
        self.assertIsNone(main.paused_task)

    def test_unrelated_requests_preserve_progress_until_discarded(self):
        self.pause()
        paused = main.paused_task
        self.mock(main, "get_battery_status", return_value="70%")
        main.process_command("Check battery")
        main.process_command("List controls")
        self.assertIs(main.paused_task, paused)
        main.process_command("Forget the paused task")
        self.assertIsNone(main.paused_task)
        main.process_command("Continue")
        self.chat.assert_called_once()
        self.gui.apply.assert_not_called()

    def test_new_task_replaces_the_old_one(self):
        self.pause()
        self.listen.side_effect = ["no", YES, YES]
        main.process_command('Type "Testing"')
        main.process_command(PHRASE)
        self.gui.apply.assert_called_once_with(VIEW, "type", DOC, "Testing")
        self.assertIsNone(main.paused_task)

    def test_interruption_during_planning_restarts_with_fresh_suggestion(self):
        def interrupt(*args, **kwargs):
            main.stop_desktop_task()
            return '{"action":"click","label":"Save"}'
        self.local.side_effect = interrupt
        main.process_command("Computer task, find the editor")
        self.assertIsNotNone(main.paused_task)
        self.local.side_effect = None
        self.local.return_value = '{"action":"scroll","value":"down"}'
        main.process_command(PHRASE)
        self.gui.apply.assert_called_once_with(VIEW, "press", None, "page down")

    def test_resume_keeps_six_step_limit(self):
        buttons = tuple(Control(str(i), "Button", (i,)) for i in range(6))
        views = [View(APP, f"Page {i}", buttons) for i in range(7)]
        self.gui.observe.side_effect = [*views[:6], views[5], views[6]]
        actions = ['{"action":"click","label":"%d"}' % i for i in range(6)]
        self.local.side_effect = [*actions, actions[-1]]
        self.listen.side_effect = [YES] * 6 + ["no", YES, YES]
        main.process_command("Computer task, follow the numbers")
        self.assertEqual(self.gui.apply.call_count, 5)
        main.process_command(PHRASE)
        self.assertEqual(self.gui.apply.call_count, 6)
        self.assertIn("six-step limit", self.say.call_args.args[0])
        self.assertIsNone(main.paused_task)

    def test_no_checkpoint_for_invalid_steps(self):
        main.process_command("Click Missing")
        self.assertIsNone(main.paused_task)
        self.gui.apply.assert_not_called()

    def test_planner_rechecks_view_and_preserves_history(self):
        changed = replace(VIEW, title="Saved")
        self.gui.observe.side_effect = [VIEW, changed, replace(changed, controls=(DOC,))]
        click = '{"action":"click","label":"Save"}'
        self.local.side_effect = [click, '{"action":"scroll","value":"down"}', '{"action":"done"}']
        self.listen.side_effect = [YES, YES, "no", YES]
        main.process_command("Computer task, save this")
        self.assertIsNotNone(main.paused_task)
        main.process_command(PHRASE)
        self.assertIn('clicking "Save"', self.say.call_args_list[-2].args[0])
        prompt = self.local.call_args.args[1]
        self.assertIn('"previous_steps": [["click", "Save", ""]]', prompt)
        self.assertNotIn("Button: Save", prompt)
        self.gui.apply.assert_called_once_with(VIEW, "click", SAVE, "")
        self.assertIsNone(main.paused_task)

    def test_resume_browser_followup_only_selects_a_link(self):
        link = Control("Example", "Hyperlink", (3,))
        view = View(Window(88, 45, "chrome"), "Results", (link, SAVE))
        self.gui.select.return_value = view.window
        self.gui.observe.return_value = view
        self.local.return_value = '{"action":"click","label":"Example"}'
        self.listen.side_effect = [YES, YES, "no", YES, YES]
        with patch.object(tasks, "browser_path", return_value="chrome.exe"), \
                patch.object(tasks.subprocess, "Popen") as launch:
            main.process_command("Open Chrome and search for tea and open the first result")
            main.process_command(PHRASE)
            launch.assert_called_once()
        self.assertNotIn("Button: Save", self.local.call_args.args[1])
        self.gui.apply.assert_called_once_with(view, "click", link, "")
