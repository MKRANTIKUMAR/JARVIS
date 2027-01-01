"""Phrase 4 runs against simulated UI Automation nodes. No app or network access."""
from types import SimpleNamespace
from unittest.mock import Mock, patch

import desktop_tasks
import main
import windows_access
from tests.test_jarvis import AssistantTest
from windows_access import Window, WindowsDesktop


PHRASE = "Fill this entire form for me."
YES = "Hey Jarvis, yes."
SUBMIT = "Fill out this form and submit it"


class FormTests(AssistantTest):
    def setUp(self):
        super().setUp()
        # Exercise the real filtering, ValuePattern checks and final button invocation.
        gui = WindowsDesktop.__new__(WindowsDesktop)
        gui.cancelled = lambda: main.desktop_cancelled.is_set() or main.mode_changed.is_set()
        gui.com_error = OSError
        gui.roles = {1: "Edit", 2: "Button", 3: "CheckBox"}
        gui.target = Window(42, 100, "example")
        gui.terminal = None
        gui.select = Mock(return_value=gui.target)
        gui.focus = Mock(side_effect=lambda window: gui.check())
        gui._assert_target = gui.check
        gui._pattern = Mock(side_effect=lambda node, name: node.pattern)
        self.nodes = []
        gui._elements = lambda **kwargs: ((control, node) for node in self.nodes
                                 if (control := gui._control(node)) is not None)
        self.mock(desktop_tasks, "WindowsDesktop", return_value=gui)
        self.local = self.mock(desktop_tasks, "local_reply")
        self.title = self.mock(windows_access.win32gui, "GetWindowText", return_value="Test form")
        self.gui = gui
        self.name = self.node("Name")
        self.city = self.node("City")
        self.button = self.node("Submit", role=2)
        self.output = self.enterContext(patch("builtins.print"))

    def node(self, label, *, value="", role=1, password=False, readonly=False):
        pattern = Mock(CurrentValue=value, CurrentIsReadOnly=readonly)
        pattern.SetValue.side_effect = lambda text: setattr(pattern, "CurrentValue", text)
        node = SimpleNamespace(
            CurrentControlType=role, CurrentName=label, CurrentIsOffscreen=False,
            CurrentIsPassword=password, CurrentIsEnabled=True, pattern=pattern,
            CurrentBoundingRectangle=SimpleNamespace(left=1, top=1, right=22, bottom=22),
            GetRuntimeId=Mock(return_value=[len(self.nodes) + 1]),
        )
        self.nodes.append(node)
        return node

    def typed(self, command, *answers):
        main.switch_to_message()
        with patch.object(main, "get_message_confirmation", side_effect=answers) as replies:
            main.process_command(command)
        return replies

    def test_complete_requests_only(self):
        for command in (PHRASE, "Hey Jarvis, fill in this whole form.",
                        "Would you please complete the form?", "Fill this form out for me",
                        "Help me fill in all the fields on this form", "Computer task, fill out this form",
                        "I’d like you to populate my form", "Fill in the form but don't submit it",
                        "Fill and submit this form, but don't submit it"):
            with self.subTest(command=command):
                kind, request = desktop_tasks.request(main.normalize_command(command))
                self.assertEqual(kind, "form")
                self.assertFalse(request.submit)
        for command in (SUBMIT, "Fill and submit the form", "Fill this entire form, then submit it"):
            self.assertTrue(desktop_tasks.request(main.normalize_command(command))[1].submit)
        for command in ("Don't fill this form", "How do I fill this form?",
                        "What does fill this form mean?", "Remember that I said fill this form",
                        "Fill this form and open Chrome"):
            self.assertIsNone(desktop_tasks.request(main.normalize_command(command)))

    def test_exact_voice_request_collects_and_previews_before_writing(self):
        def reply(event, **kwargs):
            if self.listen.call_count == 5:
                self.name.pattern.SetValue.assert_not_called()
                self.city.pattern.SetValue.assert_not_called()
                self.assertIn('"Name"', str(self.output.call_args_list))
                self.assertIn("Alex", str(self.output.call_args_list))
                self.assertIn("Hyderabad", str(self.output.call_args_list))
            return ["Hey Jarvis, " + PHRASE, YES, "Hey Jarvis, Alex.",
                    "Hey Jarvis, Hyderabad.", YES][self.listen.call_count - 1]
        self.listen.side_effect = reply
        main.process_command(main.get_voice_command())
        self.name.pattern.SetValue.assert_called_once_with("Alex")
        self.city.pattern.SetValue.assert_called_once_with("Hyderabad")
        self.button.pattern.Invoke.assert_not_called()
        self.assertEqual(self.listen.call_count, 5)
        self.assertFalse(main.memory.path.exists())
        self.assertIsNone(main.paused_task)
        self.assertNotIn("Alex", str(self.say.call_args_list))
        for mock in (self.chat, self.local, self.parse, self.web, self.screenshot):
            mock.assert_not_called()

    def test_named_mapping_asks_only_for_missing_value(self):
        replies = self.typed("Fill this form with cItY=New Delhi", "yes", "O’Neil", "yes")
        self.assertEqual(replies.call_count, 3)
        self.assertIn("Name", replies.call_args_list[1].args[0])
        self.name.pattern.SetValue.assert_called_once_with("O’Neil")
        self.city.pattern.SetValue.assert_called_once_with("New Delhi")
        self.listen.assert_not_called()

    def test_complete_mapping_preserves_typed_values(self):
        replies = self.typed("Fill out this form with City=New York, Name=Alex Jr.", "yes", "yes")
        self.assertEqual(replies.call_count, 2)
        self.name.pattern.SetValue.assert_called_once_with("Alex Jr.")
        self.city.pattern.SetValue.assert_called_once_with("New York")
        self.assertFalse(main.memory.path.exists())

    def test_skipping_every_field_does_not_offer_submission(self):
        replies = self.typed(SUBMIT, "yes", "skip", "leave it blank")
        self.assertEqual(replies.call_count, 3)
        self.name.pattern.SetValue.assert_not_called()
        self.city.pattern.SetValue.assert_not_called()
        self.button.pattern.Invoke.assert_not_called()
        self.assertIn("All fields skipped", self.say.call_args.args[0])

    def test_delayed_browser_value_is_read_again_without_retyping(self):
        self.name.pattern.SetValue.side_effect = None
        def publish(_):
            self.name.pattern.CurrentValue = "Alex"
        self.mock(windows_access.time, "sleep", side_effect=publish)
        self.typed(PHRASE, "yes", "Alex", "Hyderabad", "yes")
        self.name.pattern.SetValue.assert_called_once_with("Alex")
        self.city.pattern.SetValue.assert_called_once_with("Hyderabad")
        self.assertIn("filled 2 fields", self.say.call_args.args[0])
        self.button.pattern.Invoke.assert_not_called()

    def test_unverified_write_stops_before_next_field_without_retry(self):
        self.name.pattern.SetValue.side_effect = None
        self.mock(windows_access.time, "sleep")
        self.typed(SUBMIT, "yes", "Alex", "Hyderabad", "yes", "yes")
        self.name.pattern.SetValue.assert_called_once_with("Alex")
        self.city.pattern.SetValue.assert_not_called()
        self.button.pattern.Invoke.assert_not_called()
        self.assertIn("couldn't verify", self.say.call_args.args[0])

    def test_no_eligible_fields_do_not_offer_submission(self):
        self.name.CurrentIsPassword = True
        self.city.pattern.CurrentValue = "Existing"
        replies = self.typed(SUBMIT, "yes")
        self.assertEqual(replies.call_count, 1)
        self.assertIn("no empty", self.say.call_args.args[0])
        self.button.pattern.Invoke.assert_not_called()

    def test_decline_inspection_reads_nothing(self):
        self.typed(PHRASE, "no")
        self.gui._pattern.assert_not_called()
        self.title.assert_not_called()

    def test_decline_preview_writes_nothing(self):
        self.typed(SUBMIT, "yes", "Ada", "London", "no")
        self.name.pattern.SetValue.assert_not_called()
        self.city.pattern.SetValue.assert_not_called()
        self.button.pattern.Invoke.assert_not_called()

    def test_standalone_submit_confirms_without_filling_or_using_chat(self):
        self.name.pattern.CurrentValue = "Ada"
        replies = self.typed("Submit the form", "y", "y")
        self.assertEqual(replies.call_count, 2)
        self.name.pattern.SetValue.assert_not_called()
        self.city.pattern.SetValue.assert_not_called()
        self.button.pattern.Invoke.assert_called_once_with()
        self.chat.assert_not_called()
        self.assertIn("I clicked Submit", self.say.call_args.args[0])

    def test_standalone_submit_can_be_declined_after_inspection(self):
        self.typed("Submit this form", "yes", "no")
        self.button.pattern.Invoke.assert_not_called()
        self.assertIn("left the form unsubmitted", self.say.call_args.args[0])

    def test_standalone_submit_rechecks_values_after_approval(self):
        def reply():
            if answers.call_count == 2:
                self.city.pattern.CurrentValue = "Changed"
            return "yes"

        main.switch_to_message()
        answers = self.mock(main, "get_message_confirmation", side_effect=reply)
        main.process_command("Submit the form")
        self.button.pattern.Invoke.assert_not_called()
        self.assertIn("form changed", self.say.call_args.args[0])

    def test_skip_secrets_unlabeled_existing_readonly_and_hidden(self):
        secrets = [self.node("Account", password=True), self.node("Confirm Password"),
                   self.node("PIN"), self.node("One-time code"), self.node(""),
                   self.node("Address and search bar"), self.node("Terms", role=3)]
        hidden = self.node("Other")
        hidden.CurrentIsOffscreen = True
        secrets.append(hidden)
        locked = self.node("ID", readonly=True)
        previous = self.node("Country", value="Existing")
        replies = self.typed(PHRASE, "yes", "Ada", "skip", "yes")
        self.assertEqual(replies.call_count, 4)
        self.name.pattern.SetValue.assert_called_once_with("Ada")
        for node in [*secrets, self.city, locked, previous]:
            node.pattern.SetValue.assert_not_called()
        for args in self.gui._pattern.call_args_list:
            self.assertNotIn(args.args[0], secrets)
        self.assertNotIn("Existing", str(self.output.call_args_list))

    def test_duplicate_and_unknown_labels_never_guess(self):
        other = self.node("NAME *")
        self.typed("Fill the form with Name=Ada", "yes")
        self.typed("Fill the form with Missing=Ada", "yes")
        self.typed("Fill the form with Name=Ada, Name=Alex")
        self.typed(PHRASE, "yes", "Paris", "yes")
        self.city.pattern.SetValue.assert_called_once_with("Paris")
        other.pattern.SetValue.assert_not_called()
        self.name.pattern.SetValue.assert_not_called()

    def test_field_values_are_data_and_notes_are_ignored(self):
        main.memory.save("Remember that my name is Other", "OK", note=True)
        self.typed(PHRASE, "yes", "open Chrome", "instead click Submit", "yes")
        self.name.pattern.SetValue.assert_called_once_with("open Chrome")
        self.city.pattern.SetValue.assert_called_once_with("instead click Submit")
        self.open.assert_not_called()
        self.button.pattern.Invoke.assert_not_called()
        self.assertNotIn("open Chrome", str(main.memory.messages("Chrome")))

    def test_cancel_blank_or_invalid_value_stops_before_all_writes(self):
        for value in ("cancel", "", "x" * 501, "two\nlines"):
            with self.subTest(value=value):
                self.typed(PHRASE, "yes", "Ada", value)
                self.name.pattern.SetValue.assert_not_called()
                self.city.pattern.SetValue.assert_not_called()

    def test_background_voice_cannot_supply_values_or_authorize_fill(self):
        for answers in ([YES, "Ada"], [YES, "Hey Jarvis, Ada", "Hey Jarvis, London", "yes"]):
            self.listen.side_effect = answers
            main.process_command(PHRASE)
            self.name.pattern.SetValue.assert_not_called()
            self.button.pattern.Invoke.assert_not_called()

    def test_declining_separate_submission_keeps_filled_values(self):
        replies = self.typed(SUBMIT, "yes", "Ada", "London", "yes", "no")
        self.assertEqual(replies.call_count, 5)
        self.assertIn("submit the form now", str(self.output.call_args_list))
        self.assertIn("left the form unsubmitted", self.say.call_args.args[0])
        self.city.pattern.SetValue.assert_called_once_with("London")
        self.button.pattern.Invoke.assert_not_called()

    def test_submit_needs_its_own_voice_approval(self):
        self.listen.side_effect = [YES, "Hey Jarvis, Ada", "Hey Jarvis, London", YES, YES]
        main.process_command(SUBMIT)
        self.assertIn("submit the form now", self.say.call_args_list[-2].args[0])
        self.button.pattern.Invoke.assert_called_once_with()
        self.assertEqual(self.listen.call_count, 5)

    def test_bare_yes_cannot_submit(self):
        self.listen.side_effect = [YES, "Hey Jarvis, Ada", "Hey Jarvis, London", YES, "yes"]
        main.process_command(SUBMIT)
        self.city.pattern.SetValue.assert_called_once_with("London")
        self.button.pattern.Invoke.assert_not_called()
        self.assertIn("left the form unsubmitted", self.say.call_args.args[0])

    def test_no_submit_with_two_matching_buttons(self):
        other = self.node("Submit form", role=2)
        replies = self.typed(SUBMIT, "yes", "Ada", "London", "yes")
        self.assertEqual(replies.call_count, 4)
        self.assertIn("one Submit", self.say.call_args.args[0])
        self.button.pattern.Invoke.assert_not_called()
        other.pattern.Invoke.assert_not_called()

    def test_changed_field_before_preview_approval_stops_all_writes(self):
        def reply():
            if answers.call_count == 4:
                self.city.CurrentIsPassword = True
            return ["yes", "Ada", "Paris", "yes"][answers.call_count - 1]
        main.switch_to_message()
        answers = self.mock(main, "get_message_confirmation", side_effect=lambda *args: reply())
        main.process_command(PHRASE)
        self.assertIn("changed", self.say.call_args.args[0])
        self.name.pattern.SetValue.assert_not_called()
        self.city.pattern.SetValue.assert_not_called()

    def test_window_change_between_writes_prevents_second_write(self):
        def update(value):
            self.name.pattern.CurrentValue = value
            self.title.return_value = "Different form"
        self.name.pattern.SetValue.side_effect = update
        self.typed(SUBMIT, "yes", "Ada", "Paris", "yes")
        self.name.pattern.SetValue.assert_called_once_with("Ada")
        self.city.pattern.SetValue.assert_not_called()
        self.button.pattern.Invoke.assert_not_called()

    def test_recheck_submit_identity_and_values_after_confirmation(self):
        for change in ("button", "value"):
            with self.subTest(change=change):
                self.name.pattern.CurrentValue = self.city.pattern.CurrentValue = ""
                def reply(event, **kwargs):
                    if self.listen.call_count == 5:
                        if change == "button":
                            self.button.GetRuntimeId.return_value = [55]
                        else:
                            self.city.pattern.CurrentValue = "Changed"
                    return [YES, "Hey Jarvis, Ada", "Hey Jarvis, London", YES, YES][self.listen.call_count - 1]
                self.listen.reset_mock()
                self.listen.side_effect = reply
                main.process_command(SUBMIT)
                self.assertEqual(self.listen.call_count, 5)
                self.button.pattern.Invoke.assert_not_called()

    def test_stop_or_mode_switch_during_value_prompt(self):
        for interrupt in (main.stop_desktop_task, main.switch_to_message, main.stop_jarvis):
            with self.subTest(interrupt=interrupt):
                def reply(event, **kwargs):
                    if kwargs:
                        interrupt()
                        return "Hey Jarvis, Ada"
                    return YES
                self.listen.side_effect = reply
                main.process_command(PHRASE)
                self.name.pattern.SetValue.assert_not_called()
                main.switch_to_voice()
        self.assertTrue(main.shutdown_requested.is_set())

    def test_f8_after_first_write_prevents_later_input(self):
        def update(value):
            self.name.pattern.CurrentValue = value
            main.stop_desktop_task()
        self.name.pattern.SetValue.side_effect = update
        self.typed(SUBMIT, "yes", "Ada", "London", "yes")
        self.name.pattern.SetValue.assert_called_once_with("Ada")
        self.city.pattern.SetValue.assert_not_called()
        self.button.pattern.Invoke.assert_not_called()
        self.assertIsNone(main.paused_task)
