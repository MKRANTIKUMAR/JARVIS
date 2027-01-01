"""Phrase 5 tests use simulated windows, button bounds and hit tests only."""
from contextlib import contextmanager
from dataclasses import replace
from types import SimpleNamespace
from unittest.mock import Mock

import desktop_tasks as tasks
import main
import windows_access
from button_position import parse_position
from tests.test_jarvis import AssistantTest
from windows_access import Window, WindowsDesktop


PHRASE = "Click the second button from the left."
YES = "Hey Jarvis, yes."


class PositionTests(AssistantTest):
    def setUp(self):
        super().setUp()
        self.nodes = []
        # UI Automation order deliberately differs from screen order.
        self.right = self.button("Right", 160)
        self.left = self.button("Left", 10)
        self.middle = self.button("Middle", 80, top=12)

        gui = WindowsDesktop.__new__(WindowsDesktop)
        gui.cancelled = lambda: main.desktop_cancelled.is_set() or main.mode_changed.is_set()
        gui.com_error = OSError
        gui.roles = {1: "Button", 2: "Text"}
        gui.u = SimpleNamespace(UIA_ButtonControlTypeId=1, UIA_WindowControlTypeId=3)
        gui.api = Mock()
        gui.api.ElementFromPoint.side_effect = self.hit
        gui.target = Window(42, 123, "fixture")
        gui.terminal = None
        gui.select = Mock(return_value=gui.target)
        gui.wait_for_app = Mock()
        gui.focus = Mock(side_effect=lambda window: gui.check())
        gui._assert_target = gui.check
        gui._nodes = Mock(side_effect=lambda **kwargs: SimpleNamespace(
            Length=len(self.nodes), GetElement=self.nodes.__getitem__))
        gui._pattern = Mock(side_effect=lambda node, name: node.pattern)
        self.gui = gui
        self.mock(tasks, "WindowsDesktop", return_value=gui)
        self.title = self.mock(windows_access.win32gui, "GetWindowText", return_value="Test window")
        self.window_at = self.mock(windows_access.win32gui, "WindowFromPoint", return_value=42)
        self.ancestor = self.mock(windows_access.win32gui, "GetAncestor", return_value=42)
        self.local = self.mock(tasks, "local_reply")
        self.listen.return_value = YES

    def button(self, name, left, top=10):
        node = SimpleNamespace(
            CurrentName=name, CurrentIsEnabled=True, CurrentIsPassword=False,
            CurrentControlType=1, CurrentIsOffscreen=False, pattern=Mock(),
            GetRuntimeId=Mock(return_value=[len(self.nodes) + 1]),
            CurrentBoundingRectangle=SimpleNamespace(left=left, top=top, right=left+50, bottom=top+25),
        )
        self.nodes.append(node)
        return node

    def hit(self, point):
        for node in self.nodes:
            rect = node.CurrentBoundingRectangle
            if rect.left <= point.x < rect.right and rect.top <= point.y < rect.bottom:
                return node
        return None

    def second_row(self):
        self.button("Bottom left", 20, 80)
        return self.button("Bottom right", 120, 80)

    def assert_no_clicks(self):
        for node in self.nodes:
            node.pattern.Invoke.assert_not_called()

    def test_exact_voice_request_orders_by_position(self):
        self.listen.side_effect = ["Hey Jarvis, " + PHRASE, YES]
        main.process_command(main.get_voice_command())
        self.middle.pattern.Invoke.assert_called_once_with()
        self.right.pattern.Invoke.assert_not_called()
        self.left.pattern.Invoke.assert_not_called()
        prompt = self.say.call_args_list[0].args[0]
        for detail in ("Middle", "2 from the left", "row 1", "fixture", "Test window"):
            self.assertIn(detail, prompt)
        self.assertEqual(self.listen.call_count, 2)
        self.assertFalse(main.memory.path.exists())
        for mock in (self.chat, self.local, self.parse, self.web, self.screenshot):
            mock.assert_not_called()

    def test_measurement_and_hit_test_share_the_same_display_scale(self):
        scaled = False

        @contextmanager
        def pixels():
            nonlocal scaled
            scaled = True
            try:
                yield
            finally:
                scaled = False

        node = self.middle

        class ScaledButton:
            def __getattr__(self, name):
                if name == "CurrentBoundingRectangle" and not scaled:
                    return SimpleNamespace(left=80, top=12, right=130, bottom=37)
                return getattr(node, name)

        node.CurrentBoundingRectangle = SimpleNamespace(left=100, top=15, right=162, bottom=46)
        self.mock(windows_access, "_physical_pixels", side_effect=pixels)
        def hit(point):
            self.assertTrue(scaled)
            self.assertEqual(point, (131, 30))
            return node
        self.mock(self.gui, "_button_at", side_effect=hit)
        self.assertIsNotNone(self.gui._visible_button(ScaledButton()))
        self.assertFalse(scaled)

    def test_paraphrases_and_non_commands(self):
        for phrase in ("Can you click on the 2nd button from the left?",
                       "Tap the second one on the left", "Please hit button number two from the left",
                       "Select the second from the left", "Press the second button counting from the left",
                       "Computer task, click the second button from the left"):
            with self.subTest(phrase=phrase):
                route, position = tasks.request(main.normalize_command(phrase))
                self.assertEqual((route, position.number, position.side), ("position", 2, "left"))
        for phrase in ("Don't click the second button from the left",
                       "What is the second button from the left?", "How do I " + PHRASE,
                       "Remember that I said " + PHRASE, "second row", "click Save", "click it"):
            self.assertIsNone(parse_position(phrase))

    def test_text_mode_and_explicit_row_from_right(self):
        target = self.second_row()
        main.switch_to_message()
        reply = self.mock(main, "get_message_confirmation", return_value="yes")
        main.process_command("Click the first button from the right in the bottom row")
        reply.assert_called_once()
        target.pattern.Invoke.assert_called_once_with()
        self.listen.assert_not_called()

    def test_voice_clarification_requires_a_row_then_confirmation(self):
        target = self.second_row()
        main.process_command(PHRASE)
        self.assertIn("Which row", self.say.call_args.args[0])
        self.assertIn('row 1 has "Middle"', self.say.call_args.args[0])
        self.assertIn('row 2 has "Bottom right"', self.say.call_args.args[0])
        self.listen.assert_not_called()
        self.assert_no_clicks()
        main.process_command("yes")
        self.listen.assert_not_called()
        self.listen.side_effect = ["Hey Jarvis, the bottom row", YES]
        main.process_command(main.get_voice_command())
        target.pattern.Invoke.assert_called_once_with()
        self.middle.pattern.Invoke.assert_not_called()
        self.assertIsNone(main.pending_button)

    def test_vague_followup_cannot_switch_to_pointer_selection(self):
        self.second_row()
        main.process_command(PHRASE)
        main.process_command("Press that one")
        self.assertIn("Which row", self.say.call_args.args[0])
        self.listen.assert_not_called()
        self.assert_no_clicks()
        main.process_command("The one in the top row")
        self.middle.pattern.Invoke.assert_called_once_with()

    def test_unique_label_selects_offered_row_after_confirmation(self):
        selected = self.second_row()
        main.process_command(PHRASE)
        self.assert_no_clicks()
        main.process_command("Bottom right")
        self.listen.assert_called_once()
        selected.pattern.Invoke.assert_called_once_with()

    def test_duplicate_row_label_stays_ambiguous(self):
        self.second_row().CurrentName = "Middle"
        main.process_command(PHRASE)
        main.process_command("Middle")
        self.assert_no_clicks()
        self.listen.assert_not_called()

    def test_typed_row_followup_and_cancellation(self):
        self.second_row()
        main.switch_to_message()
        reply = self.mock(main, "get_message_confirmation", return_value="no")
        main.process_command(PHRASE)
        main.process_command("row two")
        reply.assert_called_once()
        self.assert_no_clicks()
        main.process_command(PHRASE)
        main.process_command("cancel")
        self.assertIsNone(main.pending_button)
        reply.assert_called_once()

    def test_only_row_with_enough_buttons(self):
        self.button("Single", 60, 80)
        main.process_command(PHRASE)
        self.middle.pattern.Invoke.assert_called_once_with()
        self.listen.assert_called_once()

    def test_ignore_hidden_covered_empty_and_other_roles(self):
        self.button("Hidden", -60).CurrentIsOffscreen = True
        self.button("Other", -120).CurrentControlType = 2
        self.button("Empty", -180).CurrentBoundingRectangle.right = -180
        self.button("Covered", -240)
        self.window_at.side_effect = lambda point: 0 if point[0] < -200 else 42
        main.process_command(PHRASE)
        self.middle.pattern.Invoke.assert_called_once_with()

    def test_child_icon_hit_resolves_to_parent_button(self):
        icon = SimpleNamespace(CurrentControlType=2, CurrentIsPassword=False)
        self.gui.api.ElementFromPoint.side_effect = lambda p: icon if p.x == 105 else self.hit(p)
        self.gui.api.ControlViewWalker.GetParentElement.return_value = self.middle
        main.process_command(PHRASE)
        self.middle.pattern.Invoke.assert_called_once_with()

    def test_disabled_and_unlabeled_positions_do_not_shift_the_order(self):
        self.left.CurrentIsEnabled = False
        self.middle.CurrentName = ""
        main.process_command(PHRASE)
        main.process_command("Click the first button from the left")
        self.listen.assert_not_called()
        self.assert_no_clicks()
        main.process_command("Click the third button from the left")
        self.right.pattern.Invoke.assert_called_once_with()

    def test_duplicate_names_use_identity(self):
        self.middle.CurrentName = self.right.CurrentName = self.left.CurrentName
        main.process_command(PHRASE)
        self.middle.pattern.Invoke.assert_called_once_with()
        self.left.pattern.Invoke.assert_not_called()
        self.right.pattern.Invoke.assert_not_called()

    def test_missing_position_or_overlapping_buttons_do_not_guess(self):
        main.process_command("Click the 4th button from the left")
        main.process_command("Click the second button from the left in row 3")
        self.middle.CurrentBoundingRectangle.left = 50
        main.process_command(PHRASE)
        self.listen.assert_not_called()
        self.assert_no_clicks()

    def test_tall_button_cannot_merge_two_rows(self):
        self.second_row()
        self.right.CurrentBoundingRectangle.bottom = 105
        main.process_command(PHRASE)
        self.assertIn("overlap", self.say.call_args.args[0])
        self.listen.assert_not_called()
        self.assert_no_clicks()

    def test_duplicated_identities_stop_selection(self):
        self.middle.GetRuntimeId.return_value = self.left.GetRuntimeId.return_value
        main.process_command(PHRASE)
        self.assertIn("duplicate", self.say.call_args.args[0])
        self.listen.assert_not_called()
        self.assert_no_clicks()

    def test_large_window_cannot_silently_truncate_order(self):
        self.gui._nodes.side_effect = None
        self.gui._nodes.return_value = SimpleNamespace(Length=801)
        main.process_command(PHRASE)
        self.assertIn("too many", self.say.call_args.args[0])
        self.listen.assert_not_called()
        self.assert_no_clicks()

    def test_expired_or_changed_row_context(self):
        self.second_row()
        main.process_command(PHRASE)
        main.pending_button = replace(main.pending_button, expires=0)
        main.process_command("first row")
        self.assertIn("expired", self.say.call_args.args[0])
        main.process_command(PHRASE)
        self.middle.CurrentName = "Changed"
        main.process_command("row 1")
        self.assertIn("changed", self.say.call_args.args[0])
        self.assert_no_clicks()
        self.listen.assert_not_called()

    def test_f8_and_mode_change_clear_row_choice(self):
        self.second_row()
        main.process_command(PHRASE)
        main.stop_desktop_task()
        self.assertIsNone(main.pending_button)
        main.process_command(PHRASE)
        main.switch_to_message()
        self.assertIsNone(main.pending_button)
        self.assert_no_clicks()

    def test_layout_changes_during_approval(self):
        for change in ("move", "rename", "replace", "hide", "disable", "title", "window", "insert"):
            with self.subTest(change=change):
                def approve(event):
                    if change == "move":
                        self.middle.CurrentBoundingRectangle.left += 2
                    elif change == "rename":
                        self.middle.CurrentName = "New"
                    elif change == "replace":
                        self.middle.GetRuntimeId.return_value = [99]
                    elif change == "hide":
                        self.left.CurrentIsOffscreen = True
                    elif change == "disable":
                        self.middle.CurrentIsEnabled = False
                    elif change == "title":
                        self.title.return_value = "Different"
                    elif change == "window":
                        self.gui.target = replace(self.gui.target, pid=444)
                    else:
                        self.button("New", -60)
                    return YES
                self.listen.side_effect = approve
                main.process_command(PHRASE)
                self.assertIn("changed", self.say.call_args.args[0])
                self.assert_no_clicks()
                self.middle.CurrentIsEnabled = True
                self.left.CurrentIsOffscreen = False

    def test_enumeration_order_can_change(self):
        self.listen.side_effect = lambda event: self.nodes.reverse() or YES
        main.process_command(PHRASE)
        self.middle.pattern.Invoke.assert_called_once_with()

    def test_covered_at_final_apply(self):
        self.ancestor.side_effect = [42] * 6 + [81]
        main.process_command(PHRASE)
        self.assertIn("changed", self.say.call_args.args[0])
        self.assert_no_clicks()

    def test_unaddressed_yes_and_interrupts_never_approve(self):
        self.listen.return_value = "yes"
        main.process_command(PHRASE)
        for interrupt in (main.stop_desktop_task, main.switch_to_message, main.stop_jarvis):
            self.listen.side_effect = lambda event: interrupt() or YES
            main.process_command(PHRASE)
            self.assert_no_clicks()
            main.switch_to_voice()
        self.assertTrue(main.shutdown_requested.is_set())

    def test_open_app_then_position_request(self):
        main.process_command("Open Paint and click the second button from the left")
        self.open.assert_called_once_with("Paint")
        self.gui.wait_for_app.assert_called_once_with("mspaint")
        self.middle.pattern.Invoke.assert_called_once_with()
        self.assertEqual(self.listen.call_count, 2)

    def test_button_after_search_is_not_a_request_to_choose_a_link(self):
        self.mock(tasks, "browser_path", return_value="chrome.exe")
        launch = self.mock(tasks.subprocess, "Popen")
        self.mock(tasks.time, "sleep")
        main.process_command("Open Chrome and search for tea then click the first button from the left")
        launch.assert_called_once()
        self.local.assert_not_called()
        self.left.pattern.Invoke.assert_called_once_with()

    def test_correction_replaces_original_click(self):
        self.listen.side_effect = ["Hey Jarvis, instead click the first button from the right", YES]
        main.process_command(PHRASE)
        self.middle.pattern.Invoke.assert_not_called()
        self.right.pattern.Invoke.assert_called_once_with()

    def test_ambiguous_row_stops_remaining_steps(self):
        self.second_row()
        main.process_command("Click the second button from the left then click Right")
        self.assertIn("remaining steps", self.say.call_args.args[0])
        self.listen.assert_not_called()
        main.process_command("Row 1")
        self.middle.pattern.Invoke.assert_called_once_with()
        self.right.pattern.Invoke.assert_not_called()
