"""Exercise phrase 1 with simulated UI controls and no desktop input."""
from dataclasses import replace
from unittest.mock import patch

import desktop_tasks
import main
from tests.test_jarvis import AssistantTest
from windows_access import Control, View, Window


PHRASE = "Do you see that button? Click it."
ONE = Control("Example A", "Button", (1,))
TWO = Control("Example B", "Button", (2,))
VIEW = View(Window(10, 20, "fixture"), "Test form", (ONE, TWO))


class ButtonReferenceTests(AssistantTest):
    def setUp(self):
        super().setUp()
        self.desktop = self.mock(desktop_tasks, "WindowsDesktop").return_value
        self.desktop.select.return_value = VIEW.window
        self.desktop.observe.return_value = VIEW
        self.desktop.button_at_pointer.return_value = TWO
        self.listen.return_value = "Hey Jarvis, yes."

    def test_reference_uses_only_current_visible_buttons(self):
        main.process_command(PHRASE)
        self.desktop.apply.assert_called_once_with(VIEW, "click", TWO, "")
        self.assertIn("Example B", self.say.call_args_list[0].args[0])
        self.listen.assert_called_once()
        self.chat.assert_not_called()
        self.parse.assert_not_called()
        self.desktop.screenshot.assert_not_called()
        self.assertFalse(main.memory.path.exists())

    def test_paraphrases_route_without_model(self):
        for text in ("Click that button", "See this button? Could you press it?",
                     "Do you see that button click it", "Click the button I'm pointing at",
                     "Can you see that button? Tap it.", "Click on that one"):
            with self.subTest(text=text):
                route = desktop_tasks.request(main.normalize_command(text))
                self.assertEqual(route[0], "button")
                self.assertTrue(route[1].click)
        self.assertIsNone(desktop_tasks.request("Don't click that button."))
        self.assertIsNone(desktop_tasks.request("What does click that button mean?"))

    def test_question_then_click_it_reuses_identity(self):
        main.process_command("Do you see that button?")
        self.desktop.apply.assert_not_called()
        self.listen.assert_not_called()
        self.assertIn("Example B", self.say.call_args.args[0])
        self.desktop.button_at_pointer.return_value = None
        main.process_command("Click it.")
        self.desktop.apply.assert_called_once_with(VIEW, "click", TWO, "")
        self.assertIsNone(main.pending_button)

    def test_ambiguous_target_accepts_label_then_confirms(self):
        self.desktop.button_at_pointer.return_value = None
        main.process_command(PHRASE)
        self.assertIn("Which button", self.say.call_args.args[0])
        self.listen.assert_not_called()
        self.desktop.apply.assert_not_called()
        main.process_command("The Example A one")
        self.listen.assert_called_once()
        self.desktop.apply.assert_called_once_with(VIEW, "click", ONE, "")

    def test_ambiguous_question_only_never_promotes_answer_to_click(self):
        self.desktop.button_at_pointer.return_value = None
        main.process_command("Do you see that button?")
        main.process_command("Example B")
        self.desktop.apply.assert_not_called()
        self.assertIn("Example B", self.say.call_args.args[0])

    def test_sole_button_ignores_other_roles(self):
        view = replace(VIEW, controls=(ONE, Control("Example A", "Text", (3,))))
        self.desktop.observe.return_value = view
        self.desktop.button_at_pointer.return_value = None
        main.process_command(PHRASE)
        self.desktop.apply.assert_called_once_with(view, "click", ONE, "")

    def test_no_buttons(self):
        self.desktop.observe.return_value = replace(VIEW, controls=())
        main.process_command(PHRASE)
        self.desktop.apply.assert_not_called()
        self.listen.assert_not_called()

    def test_duplicate_label_does_not_pick_an_arbitrary_button(self):
        self.desktop.observe.return_value = replace(VIEW, controls=(ONE, replace(TWO, label=ONE.label)))
        self.desktop.button_at_pointer.return_value = None
        main.process_command(PHRASE)
        main.process_command("Example A")
        self.assertIn("Several buttons", self.say.call_args.args[0])
        self.desktop.apply.assert_not_called()
        self.listen.assert_not_called()

    def test_target_changes_while_awaiting_approval(self):
        for changed in (replace(VIEW, title="Other form"),
                        replace(VIEW, window=Window(99, 20, "fixture")),
                        replace(VIEW, controls=(ONE, replace(TWO, runtime_id=(88,))))):
            with self.subTest(changed=changed):
                self.desktop.observe.side_effect = [VIEW, changed]
                main.process_command(PHRASE)
                self.desktop.apply.assert_not_called()
                self.assertIn("changed", self.say.call_args.args[0])

    def test_pointer_moves_during_confirmation(self):
        self.desktop.button_at_pointer.side_effect = [TWO, ONE]
        main.process_command(PHRASE)
        self.desktop.apply.assert_not_called()

    def test_declining_confirmation_never_clicks(self):
        self.listen.return_value = "no"
        main.process_command(PHRASE)
        self.desktop.apply.assert_not_called()
        self.assertIsNone(main.pending_button)

    def test_reference_expires_and_cannot_switch_windows(self):
        main.process_command("Do you see that button?")
        main.pending_button = replace(main.pending_button, expires=0)
        main.process_command("Click it")
        self.assertIn("expired", self.say.call_args.args[0])
        main.process_command("Do you see that button?")
        self.desktop.observe.return_value = replace(VIEW, window=Window(85, 12, "other"))
        main.process_command("Click it")
        self.desktop.apply.assert_not_called()
        self.listen.assert_not_called()

    def test_mode_change_or_cancel_forgets_question(self):
        main.process_command("Do you see that button?")
        main.switch_to_message()
        self.assertIsNone(main.pending_button)
        main.process_command("Do you see that button?")
        main.stop_desktop_task()
        self.assertIsNone(main.pending_button)
        self.desktop.apply.assert_not_called()

    def test_voice_and_message_confirmation(self):
        self.listen.side_effect = ["Hey Jarvis, " + PHRASE, "Hey Jarvis, yes."]
        main.process_command(main.get_voice_command())
        self.desktop.apply.assert_called_once_with(VIEW, "click", TWO, "")
        main.switch_to_message()
        with patch.object(main, "get_message_confirmation", return_value="no"):
            main.process_command(PHRASE)
        self.assertEqual(self.desktop.apply.call_count, 1)
