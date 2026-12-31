"""On-demand access to one visible Windows application through UI Automation."""
import io
import os
import re
import time
import winreg
from dataclasses import dataclass

import psutil
import win32con
import win32gui
import win32process


class DesktopError(Exception):
    """An instruction that cannot be completed safely in the current window."""


@dataclass(frozen=True)
class Window:
    handle: int
    pid: int
    app: str


@dataclass(frozen=True)
class Control:
    label: str
    kind: str
    runtime_id: tuple


@dataclass(frozen=True)
class ButtonBox:
    control: Control
    bounds: tuple[int, int, int, int]
    enabled: bool


@dataclass(frozen=True)
class View:
    window: Window
    title: str
    controls: tuple

    def describe(self):
        return [f"{c.kind}: {c.label}" for c in self.controls]


_TERMINALS = {"windowsterminal", "cmd", "powershell", "pwsh", "conhost", "openconsole"}
_EXCLUDED = _TERMINALS | {"credentialuibroker", "consent", "logonui", "taskmgr"}
BROWSER_NAMES = {
    "chrome": "Google Chrome", "msedge": "Microsoft Edge", "firefox": "Mozilla Firefox",
    "brave": "Brave", "vivaldi": "Vivaldi", "opera": "Opera",
}


_PRIVATE_FIELD = re.compile(
    r"password|passwd|passcode|passphrase|secret|securitycode|verificationcode|"
    r"onetime|otp|cvv|cvc|cardnumber|apikey|pincode|^pin$|^pwd$|^2fa$|^mfa$|"
    r"addressandsearch|typeaurl|searchorenter|searchortype"
)


def _form_field(control):
    """Exclude sensitive or unlabeled edits before accessing their value pattern."""
    if control.kind != "Edit" or not control.runtime_id:
        return False
    name = "".join(ch for ch in control.label.casefold() if ch.isalnum())
    if name in ("", "edit", "search", "searchbox", "addressbar") or _PRIVATE_FIELD.search(name):
        return False
    return not re.search(r"\b(?:pin|pwd|2fa|mfa)\b", control.label, re.I)


def browser_path(app):
    if app not in BROWSER_NAMES:
        raise DesktopError("I don't recognize that browser.")
    key = r"SOFTWARE\Microsoft\Windows\CurrentVersion\App Paths" + "\\" + app + ".exe"
    for hive in (winreg.HKEY_CURRENT_USER, winreg.HKEY_LOCAL_MACHINE):
        try:
            path = winreg.QueryValue(hive, key).strip('"')
            if (os.path.isabs(path) and os.path.basename(path).lower() == app + ".exe"
                    and os.path.isfile(path)):
                return path
        except OSError:
            continue
    raise DesktopError("I couldn't locate that browser in Windows.")


def _window(handle):
    if not handle or not win32gui.IsWindow(handle):
        raise DesktopError("The selected window is no longer available.")
    _, pid = win32process.GetWindowThreadProcessId(handle)
    app = psutil.Process(pid).name().lower().removesuffix(".exe")
    if win32gui.GetClassName(handle) in ("ConsoleWindowClass", "CASCADIA_HOSTING_WINDOW_CLASS"):
        app = "conhost"
    return Window(handle, pid, app)


def _visible(handle):
    return (win32gui.IsWindowVisible(handle) and not win32gui.IsIconic(handle)
            and win32gui.GetWindowText(handle).strip()
            and win32gui.GetClassName(handle) not in ("Shell_TrayWnd", "Progman", "WorkerW"))


class WindowsDesktop:
    def __init__(self, cancelled):
        from comtypes import COMError, client

        self.com_error = COMError
        self.u = client.GetModule("UIAutomationCore.dll")
        self.api = client.CreateObject(self.u.CUIAutomation, interface=self.u.IUIAutomation)
        self.cancelled = cancelled
        self.terminal = None
        self.target = None
        self.roles = {getattr(self.u, f"UIA_{role}ControlTypeId"): role for role in (
            "Button", "CheckBox", "ComboBox", "Hyperlink", "MenuItem", "TabItem",
            "Edit", "Document", "ListItem", "RadioButton", "TreeItem", "Text",
        )}

    def check(self):
        if self.cancelled():
            raise DesktopError("Task stopped.")

    def select(self, launching=False):
        current = _window(win32gui.GetForegroundWindow())
        if current.app in _TERMINALS:
            # In message mode CMD is in front. Preview the next visible app
            # rather than sending keyboard input into a console.
            self.terminal = current
            if launching:
                return current
            windows = []
            win32gui.EnumWindows(lambda h, _: windows.append(h) or True, None)
            for handle in windows:
                try:
                    if _visible(handle):
                        candidate = _window(handle)
                        if candidate.app not in _EXCLUDED:
                            current = candidate
                            break
                except (OSError, psutil.Error, DesktopError):
                    continue
        if current.app in _EXCLUDED or not _visible(current.handle):
            raise DesktopError("Bring the app you want to use to the front and try again.")
        self.target = current
        return current

    def wait_for_app(self, app):
        for _ in range(50):
            self.check()
            handle = win32gui.GetForegroundWindow()
            if handle and _visible(handle):
                window = _window(handle)
                if window.app == app:
                    self.target = window
                    return
            time.sleep(0.1)
        raise DesktopError("The expected app didn't come to the front. I stopped there.")

    def focus(self, window):
        self.check()
        if _window(window.handle) != window or not _visible(window.handle):
            raise DesktopError("The selected window changed. Please try again.")
        current = win32gui.GetForegroundWindow()
        if current != window.handle:
            other = self.terminal if window == self.target else self.target
            if not other or current != other.handle:
                raise DesktopError("You switched windows. I stopped the task.")
            win32gui.SetForegroundWindow(window.handle)
            time.sleep(0.12)
        self.check()
        if win32gui.GetForegroundWindow() != window.handle:
            raise DesktopError("Windows didn't switch to the selected app.")

    def prompt_focus(self):
        if self.terminal and self.target and win32gui.GetForegroundWindow() == self.target.handle:
            self.focus(self.terminal)

    def _control(self, element):
        role = self.roles.get(element.CurrentControlType)
        if not role or element.CurrentIsOffscreen or element.CurrentIsPassword:
            return None
        if not element.CurrentIsEnabled:
            return None
        rect = element.CurrentBoundingRectangle
        if rect.right <= rect.left or rect.bottom <= rect.top:
            return None
        label = " ".join((element.CurrentName or "").split())[:120]
        if not label and role not in ("Edit", "Document"):
            return None
        return Control(label or role, role, tuple(element.GetRuntimeId()))

    def _nodes(self):
        root = self.api.ElementFromHandle(self.target.handle)
        return root.FindAll(self.u.TreeScope_Descendants, self.api.ControlViewCondition)

    def _elements(self):
        nodes = self._nodes()
        for index in range(min(nodes.Length, 800)):
            self.check()
            try:
                node = nodes.GetElement(index)
                control = self._control(node)
            except (OSError, ValueError, TypeError, self.com_error):
                continue
            if control:
                yield control, node

    def observe(self):
        self.focus(self.target)
        title = win32gui.GetWindowText(self.target.handle)
        controls = tuple(c for c, _ in self._elements())
        self._assert_target()
        return View(self.target, title, controls)

    def observe_form(self):
        """Read writable fields locally. Keep values out of general desktop views."""
        self.focus(self.target)
        title = win32gui.GetWindowText(self.target.handle)
        controls, values = [], {}
        for control, node in self._elements():
            controls.append(control)
            if not _form_field(control) or node.CurrentIsPassword:
                continue
            try:
                pattern = self._pattern(node, "Value")
                if pattern and not pattern.CurrentIsReadOnly:
                    values[control] = pattern.CurrentValue
            except (OSError, self.com_error):
                continue
        self._assert_target()
        if win32gui.GetWindowText(self.target.handle) != title:
            raise DesktopError("The form window changed. Please check the app.")
        return View(self.target, title, tuple(controls)), values

    def button_at_pointer(self, view):
        import win32api

        self._assert_target()
        node = self._button_at(win32api.GetCursorPos())
        button = self._control(node) if node else None
        return button if button in view.controls else None

    def _button_at(self, point):
        """Hit-test the target window. A button may contain a text or icon child."""
        from ctypes.wintypes import POINT

        handle = win32gui.WindowFromPoint(point)
        if not handle or win32gui.GetAncestor(handle, win32con.GA_ROOT) != self.target.handle:
            return None
        node = self.api.ElementFromPoint(POINT(*point))
        walker = self.api.ControlViewWalker
        for _ in range(6):
            if not node or node.CurrentIsPassword or node.CurrentControlType == self.u.UIA_WindowControlTypeId:
                break
            if node.CurrentControlType == self.u.UIA_ButtonControlTypeId:
                return node
            node = walker.GetParentElement(node)
        return None

    def _visible_button(self, node):
        if (node.CurrentControlType != self.u.UIA_ButtonControlTypeId
                or node.CurrentIsOffscreen or node.CurrentIsPassword):
            return None
        rect = node.CurrentBoundingRectangle
        if rect.right <= rect.left or rect.bottom <= rect.top:
            return None
        center = ((rect.left + rect.right) // 2, (rect.top + rect.bottom) // 2)
        hit = self._button_at(center)
        identity = tuple(node.GetRuntimeId())
        if not hit or tuple(hit.GetRuntimeId()) != identity:
            return None
        if not identity:
            raise DesktopError("Windows couldn't identify a button reliably. Try a label.")
        # Unnamed and disabled buttons still occupy a visible position.
        label = " ".join((node.CurrentName or "").split())[:120]
        return ButtonBox(Control(label, "Button", identity),
                         (rect.left, rect.top, rect.right, rect.bottom), bool(node.CurrentIsEnabled))

    def observe_buttons(self):
        self.focus(self.target)
        title = win32gui.GetWindowText(self.target.handle)
        nodes = self._nodes()
        if nodes.Length > 800:
            raise DesktopError("There are too many controls to verify button order. Try a label.")
        boxes = []
        for index in range(nodes.Length):
            self.check()
            box = self._visible_button(nodes.GetElement(index))
            if box:
                boxes.append(box)
        self._assert_target()
        if win32gui.GetWindowText(self.target.handle) != title:
            raise DesktopError("The window changed while I checked the buttons.")
        return View(self.target, title, tuple(b.control for b in boxes)), boxes

    def _assert_target(self):
        self.check()
        if _window(win32gui.GetForegroundWindow()) != self.target:
            raise DesktopError("The active app changed. I stopped the task.")

    def screenshot(self):
        from PIL import ImageGrab
        self.focus(self.target)
        if self.api.GetFocusedElement().CurrentIsPassword:
            raise DesktopError("I won't capture a window while a password field is active.")
        image = ImageGrab.grab(window=self.target.handle)
        self._assert_target()
        image.thumbnail((1280, 900))
        data = io.BytesIO()
        image.save(data, format="PNG")
        return data.getvalue()

    def _pattern(self, node, name):
        pointer = node.GetCurrentPattern(getattr(self.u, "UIA_" + name + "PatternId"))
        if pointer:
            return pointer.QueryInterface(getattr(self.u, "IUIAutomation" + name + "Pattern"))
        return None

    def _click_verified(self, node, control):
        """Use a mouse click only if Windows hit-tests the same visible control."""
        from ctypes.wintypes import POINT
        import win32api

        rect = node.CurrentBoundingRectangle
        x, y = (rect.left + rect.right) // 2, (rect.top + rect.bottom) // 2
        self._assert_target()
        if self._control(self.api.ElementFromPoint(POINT(x, y))) != control:
            raise DesktopError("The control is covered or moved. I didn't click.")
        win32api.SetCursorPos((x, y))
        time.sleep(0.12)
        self._assert_target()
        if win32api.GetCursorPos() != (x, y) or self._control(self.api.ElementFromPoint(POINT(x, y))) != control:
            raise DesktopError("The pointer or control moved. I didn't click.")
        win32api.mouse_event(win32con.MOUSEEVENTF_LEFTDOWN, 0, 0, 0, 0)
        win32api.mouse_event(win32con.MOUSEEVENTF_LEFTUP, 0, 0, 0, 0)

    def apply(self, view, action, control, value, *, expected_button=None):
        """Recheck identity after confirmation. Never click guessed coordinates."""
        import keyboard
        self.focus(view.window)
        if win32gui.GetWindowText(view.window.handle) != view.title:
            raise DesktopError("The window title changed. Please check the app and try again.")
        if control:
            node = next((n for c, n in self._elements() if c == control), None)
            if node is None:
                raise DesktopError("That control changed before I could use it.")
        self._assert_target()
        if action == "click":
            if expected_button and self._visible_button(node) != expected_button:
                raise DesktopError("The button moved or changed. I didn't click.")
            for name, method in (("Invoke", "Invoke"), ("SelectionItem", "Select"),
                                 ("Toggle", "Toggle"), ("ExpandCollapse", "Expand")):
                pattern = self._pattern(node, name)
                if pattern:
                    self._assert_target()
                    getattr(pattern, method)()
                    return
            self._click_verified(node, control)
            return
        if action == "type":
            pattern = self._pattern(node, "Value")
            if pattern and not pattern.CurrentIsReadOnly:
                if pattern.CurrentValue:
                    raise DesktopError("That field already contains text. Choose an empty field.")
                self._assert_target()
                pattern.SetValue(value)
                if pattern.CurrentValue != value:
                    raise DesktopError("I couldn't verify the text. Please check the field.")
                return
            if view.window.app != "notepad" or control.kind != "Document":
                raise DesktopError("That field doesn't support safe typing.")
            pattern = self._pattern(node, "Text")
            if not pattern or pattern.DocumentRange.GetText(2).strip("\r\n"):
                raise DesktopError("Open a blank Notepad tab first.")
            node.SetFocus()
            self._assert_target()
            if not node.CurrentHasKeyboardFocus:
                raise DesktopError("The editor lost focus.")
            keyboard.write(value, exact=True)
            time.sleep(0.15)
            if pattern.DocumentRange.GetText(-1).rstrip("\r\n") != value:
                raise DesktopError("I couldn't verify the typed text. Check Notepad.")
            return
        if action == "press" and value in ("tab", "shift+tab", "esc", "up", "down",
                                           "left", "right", "page up", "page down", "enter"):
            if self.api.GetFocusedElement().CurrentIsPassword:
                raise DesktopError("I won't send keys to a password field.")
            self._assert_target()
            keyboard.send(value)
            return
        raise DesktopError("Unsupported desktop action.")
