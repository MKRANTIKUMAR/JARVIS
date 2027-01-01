"""Read-only window tests use fake Win32 handles, control labels and pixels."""
import threading
from unittest.mock import Mock, patch

from PIL import Image, ImageGrab

import desktop_tasks as tasks
import main
from tests.test_jarvis import AssistantTest
import windows_access as win


CMD = win.Window(10, 1, "conhost")
CHROME = win.Window(20, 2, "chrome")


class WindowCaptureTests(AssistantTest):
    def setUp(self):
        super().setUp()
        main.switch_to_message()
        self.mock(main, "desktop_active", new=threading.Event())
        self.mock(main, "desktop_cancelled", new=threading.Event())
        self.reply = self.mock(main, "get_message_confirmation", return_value="y")
        self.gui = win.WindowsDesktop.__new__(win.WindowsDesktop)
        self.gui.cancelled = main.desktop_cancelled.is_set
        self.gui.target = self.gui.terminal = None
        self.gui.com_error = RuntimeError
        self.gui.u = Mock()
        self.gui.api = Mock()
        self.gui.api.GetFocusedElement.return_value.CurrentIsPassword = False
        self.root = self.gui.api.ElementFromHandle.return_value
        self.root.FindFirst.return_value = None
        self.mock(tasks, "WindowsDesktop", return_value=self.gui)
        self.windows = {10: CMD, 20: CHROME, 30: win.Window(30, 3, "other")}
        self.mock(win, "_window", side_effect=self.windows.__getitem__)
        self.visible = self.mock(win, "_visible", return_value=True)
        self.mock(win.win32gui, "EnumWindows", side_effect=lambda visit, arg: visit(20, arg))
        self.front = self.mock(win.win32gui, "GetForegroundWindow", return_value=10)
        self.mock(win.win32gui, "GetWindowText", return_value="Practice form")
        self.switch = self.mock(win.win32gui, "SetForegroundWindow",
                                side_effect=win.win32gui.error(0, "SetForegroundWindow", ""))
        self.grab = self.mock(ImageGrab, "grab", side_effect=lambda **kw: Image.new("RGB", (200, 100), "white"))
        self.render = self.mock(win, "_render_window", side_effect=lambda h: Image.new("RGB", (30, 20), "blue"))
        self.model = self.mock(tasks, "local_reply", return_value="A practice form.")

    def run_question(self):
        main.process_command("whats on my screen")
        self.reply.assert_called_once()
        self.chat.assert_not_called()
        self.web.assert_not_called()
        self.assertFalse(main.memory.path.exists())

    def test_y_in_cmd_reads_only_chrome_without_switching_focus(self):
        with patch("builtins.print") as output, patch.object(self.gui, "prompt_focus") as focus:
            self.run_question()
        output.assert_any_call("\nJARVIS: Read one image of Google Chrome locally without switching windows?")
        focus.assert_not_called()
        self.switch.assert_not_called()
        self.gui.api.ElementFromHandle.assert_called_with(CHROME.handle)
        self.grab.assert_called_once_with(window=CHROME.handle)
        self.render.assert_not_called()
        self.model.assert_called_once()
        self.assertTrue(self.model.call_args.kwargs["image"].startswith(b"\x89PNG"))
        self.say.assert_called_once_with("A practice form.")

    def test_black_chrome_image_uses_same_window_for_full_content(self):
        self.grab.side_effect = lambda **kw: Image.new("RGB", (30, 20), "black")
        self.run_question()
        self.grab.assert_called_once_with(window=CHROME.handle)
        self.render.assert_called_once_with(CHROME.handle)
        self.switch.assert_not_called()
        self.model.assert_called_once()
        self.say.assert_called_once_with("A practice form.")

    def test_two_black_images_never_reach_model(self):
        self.grab.side_effect = lambda **kw: Image.new("RGB", (30, 20), "black")
        self.render.side_effect = lambda h: Image.new("RGB", (30, 20), "black")
        self.run_question()
        self.assertIn("blank", self.say.call_args.args[0].lower())
        self.model.assert_not_called()

    def test_tab_changed_before_render_stops_capture(self):
        def changed(**kwargs):
            win.win32gui.GetWindowText.return_value = "Different tab"
            return Image.new("RGB", (30, 20), "black")
        self.grab.side_effect = changed
        self.run_question()
        self.render.assert_not_called()
        self.model.assert_not_called()

    def test_stop_during_capture_cancels_render_and_vision(self):
        def stop(**kwargs):
            main.stop_desktop_task()
            return Image.new("RGB", (30, 20), "black")
        self.grab.side_effect = stop
        self.run_question()
        self.render.assert_not_called()
        self.model.assert_not_called()
        self.say.assert_not_called()

    def test_background_password_refuses_before_grabbing(self):
        self.root.FindFirst.return_value = Mock(CurrentIsPassword=True)
        self.run_question()
        self.assertIn("password", self.say.call_args.args[0].lower())
        self.grab.assert_not_called()
        self.model.assert_not_called()

    def test_foreground_password_is_still_protected(self):
        self.front.return_value = CHROME.handle
        self.gui.api.GetFocusedElement.return_value.CurrentIsPassword = True
        self.run_question()
        self.assertIn("password", self.say.call_args.args[0].lower())
        self.grab.assert_not_called()
        self.model.assert_not_called()

    def test_window_replaced_during_approval(self):
        def replace():
            self.windows[20] = win.Window(20, 4, "chrome")
            return "y"
        self.reply.side_effect = replace
        self.run_question()
        self.grab.assert_not_called()
        self.model.assert_not_called()

    def test_unrelated_switch_during_capture_discards_image(self):
        def switched(**kwargs):
            self.front.return_value = 30
            return Image.new("RGB", (20, 10))
        self.grab.side_effect = switched
        self.run_question()
        self.grab.assert_called_once_with(window=CHROME.handle)
        self.model.assert_not_called()
        self.switch.assert_not_called()

    def test_capture_failure_never_retries_with_full_screen(self):
        self.grab.side_effect = OSError("capture failed")
        self.run_question()
        self.grab.assert_called_once_with(window=CHROME.handle)
        self.assertIn("capture", self.say.call_args.args[0].lower())
        self.model.assert_not_called()

    def test_failed_password_check_stops_capture(self):
        self.root.FindFirst.side_effect = RuntimeError("unavailable")
        self.run_question()
        self.grab.assert_not_called()
        self.model.assert_not_called()
        self.assertIn("password", self.say.call_args.args[0].lower())

    def test_actions_still_require_foreground(self):
        self.gui.terminal, self.gui.target = CMD, CHROME
        with self.assertRaisesRegex(win.DesktopError, "switch"):
            self.gui.focus(CHROME)
        self.switch.assert_called_once_with(CHROME.handle)

    def test_browser_verification_waits_for_exact_app_and_can_be_interrupted(self):
        self.front.side_effect = [30, CHROME.handle]
        with patch.object(win.time, "sleep"):
            self.assertEqual(win.wait_for_window("chrome"), CHROME)
        with self.assertRaisesRegex(win.DesktopError, "stopped"):
            win.wait_for_window("chrome", lambda: True)
        self.assertEqual(self.front.call_count, 2)

    def test_list_controls_in_cmd_reads_browser_page_without_switching(self):
        self.gui.roles = {1: "Edit", 2: "Button", 3: "Text"}
        page = Mock(CurrentIsOffscreen=False)
        self.root.FindFirst.return_value = page
        nodes = page.FindAll.return_value
        items = [(1, "Name"), (1, "City"), (1, "Note"), (2, "Save draft"),
                 (2, "Preview"), (2, "Submit"), (3, "Note"), (1, "Password")]
        nodes.Length = len(items)
        elements = []
        for i, (role, label) in enumerate(items):
            element = Mock(CurrentControlType=role, CurrentName=label,
                           CurrentIsOffscreen=False, CurrentIsEnabled=True,
                           CurrentIsPassword=label == "Password",
                           CurrentBoundingRectangle=Mock(left=1, top=2, right=3, bottom=4))
            element.GetRuntimeId.return_value = (i,)
            elements.append(element)
        nodes.GetElement.side_effect = elements.__getitem__
        with patch.object(self.gui, "prompt_focus") as focus:
            main.process_command("list controls")
        self.reply.assert_called_once()
        self.say.assert_called_once_with("Edit: Name, Edit: City, Edit: Note, "
                                         "Button: Save draft, Button: Preview, Button: Submit")
        focus.assert_not_called()
        self.switch.assert_not_called()
        self.root.FindAll.assert_not_called()
        self.grab.assert_not_called()
        self.model.assert_not_called()
        self.chat.assert_not_called()
        self.assertFalse(main.memory.path.exists())

    def test_declining_list_never_reads_or_switches(self):
        self.reply.return_value = "no"
        main.process_command("list controls")
        self.gui.api.ElementFromHandle.assert_not_called()
        self.switch.assert_not_called()

    def test_browser_waits_for_page_instead_of_returning_toolbar(self):
        page = Mock(CurrentIsOffscreen=False)
        self.root.FindFirst.side_effect = [None, page]
        page.FindAll.return_value.Length = 0
        with patch.object(win.time, "sleep"):
            main.process_command("list controls")
        self.assertEqual(self.root.FindFirst.call_count, 2)
        self.root.FindAll.assert_not_called()
        page.FindAll.assert_called_once()

    def test_missing_page_explains_how_to_retry(self):
        with patch.object(win.time, "sleep"):
            main.process_command("list controls")
        self.assertIn("visible beside CMD", self.say.call_args.args[0])
        self.root.FindAll.assert_not_called()
        self.switch.assert_not_called()

    def test_browser_position_and_form_reads_exclude_window_buttons_and_address_bar(self):
        page = Mock(CurrentIsOffscreen=False)
        self.root.FindFirst.return_value = page
        page.FindAll.return_value.Length = 0
        self.gui.target = CHROME
        self.front.return_value = CHROME.handle
        self.gui.observe_buttons()
        self.gui.observe_form()
        self.gui.observe(page_only=True)
        self.assertEqual(page.FindAll.call_count, 3)
        self.root.FindAll.assert_not_called()

    def test_list_discards_labels_when_the_page_changes(self):
        win.win32gui.GetWindowText.side_effect = ["Practice form", "Other tab"]
        with patch.object(self.gui, "_elements", return_value=[(win.Control("Save", "Button", (1,)), None)]):
            main.process_command("list controls")
        self.assertIn("discarded", self.say.call_args.args[0])
        self.switch.assert_not_called()

    def test_denied_return_to_cmd_preserves_completed_task_and_original_error(self):
        self.gui.terminal, self.gui.target = CMD, CHROME
        self.front.return_value = CHROME.handle
        task = tasks.DesktopTask(Mock(), lambda: False, Mock(), desktop=self.gui)
        with patch.object(task, "run", return_value="Done.") as run:
            self.assertEqual(task.execute("steps", "click Save"), "Done.")
            run.assert_called_once()
            run.side_effect = win.DesktopError("The control changed.")
            with self.assertRaisesRegex(win.DesktopError, "control changed"):
                task.execute("steps", "click Save")
        self.assertEqual(self.switch.call_count, 2)
        self.switch.assert_called_with(CMD.handle)
