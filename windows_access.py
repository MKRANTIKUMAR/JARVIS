"""On-demand access to one visible Windows application through UI Automation."""
import io
import os
import re
import time
import winreg
from contextlib import ExitStack, contextmanager
from dataclasses import dataclass

import psutil
import win32con
import win32gui
import win32process


class DesktopError(Exception):
    """An instruction that cannot be completed safely in the current window."""


class _SwitchDenied(DesktopError):
    """Windows refused to bring an otherwise valid window to the front."""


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


def wait_for_window(app, cancelled=None):
    """Check Windows after a launch, including browsers reusing a running process."""
    for _ in range(50):
        if cancelled and cancelled():
            raise DesktopError("Task stopped.")
        handle = win32gui.GetForegroundWindow()
        try:
            if handle and _visible(handle):
                window = _window(handle)
                if window.app == app:
                    return window
        except (win32gui.error, OSError, psutil.Error, DesktopError):
            # A startup window may disappear while it is being identified.
            pass
        time.sleep(0.1)
    raise DesktopError("The expected app didn't come to the front. I stopped there.")


@contextmanager
def _physical_pixels():
    """Use UI Automation's physical pixels for Win32 lookups on scaled displays."""
    import ctypes

    dpi = ctypes.WinDLL("user32", use_last_error=True).SetThreadDpiAwarenessContext
    dpi.argtypes = (ctypes.c_void_p,)
    dpi.restype = ctypes.c_void_p
    previous = dpi(-4)  # DPI_AWARENESS_CONTEXT_PER_MONITOR_AWARE_V2
    if not previous:
        raise DesktopError("Windows couldn't verify display scaling. I stopped.")
    try:
        yield
    finally:
        dpi(previous)


@_physical_pixels()
def _render_window(handle):
    """Ask a GPU-rendered window to paint itself, without copying the desktop."""
    import ctypes
    from ctypes import wintypes
    import win32ui
    from PIL import Image

    paint = ctypes.WinDLL("user32").PrintWindow
    paint.argtypes = (wintypes.HWND, wintypes.HDC, wintypes.UINT)
    paint.restype = wintypes.BOOL
    try:
        with ExitStack() as cleanup:
            left, top, right, bottom = win32gui.GetWindowRect(handle)
            width, height = right - left, bottom - top
            if width <= 0 or height <= 0:
                raise DesktopError("The window is too small to capture.")
            dc = win32gui.GetWindowDC(handle)
            cleanup.callback(win32gui.ReleaseDC, handle, dc)
            source = win32ui.CreateDCFromHandle(dc)
            buffer = source.CreateCompatibleDC()
            cleanup.callback(buffer.DeleteDC)
            bitmap = win32ui.CreateBitmap()
            bitmap.CreateCompatibleBitmap(source, width, height)
            cleanup.callback(win32gui.DeleteObject, bitmap.GetHandle())
            old = buffer.SelectObject(bitmap)
            cleanup.callback(buffer.SelectObject, old)
            if not paint(handle, buffer.GetSafeHdc(), 2):  # PW_RENDERFULLCONTENT
                raise DesktopError("Windows couldn't capture this window. Try another visible window.")
            return Image.frombytes("RGB", (width, height), bitmap.GetBitmapBits(True), "raw", "BGRX", 0, 1)
    except win32ui.error as error:
        raise DesktopError("Windows couldn't render the selected window.") from error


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
                except (win32gui.error, OSError, psutil.Error, DesktopError):
                    continue
        if current.app in _EXCLUDED or not _visible(current.handle):
            raise DesktopError("Bring the app you want to use to the front and try again.")
        self.target = current
        return current

    def wait_for_app(self, app):
        self.target = wait_for_window(app, self.cancelled)

    def focus(self, window):
        self.check()
        if _window(window.handle) != window or not _visible(window.handle):
            raise DesktopError("The selected window changed. Please try again.")
        current = win32gui.GetForegroundWindow()
        if current != window.handle:
            other = self.terminal if window == self.target else self.target
            if not other or current != other.handle:
                raise DesktopError("You switched windows. I stopped the task.")
            try:
                win32gui.SetForegroundWindow(window.handle)
            except win32gui.error as error:
                if win32gui.GetForegroundWindow() != window.handle:
                    raise _SwitchDenied(
                        f"Windows couldn't switch to {window.app}. Bring it to the front and try again."
                    ) from error
            time.sleep(0.12)
        self.check()
        if win32gui.GetForegroundWindow() != window.handle:
            raise _SwitchDenied("Windows didn't switch to the selected app.")

    def prompt_focus(self):
        if self.terminal and self.target and win32gui.GetForegroundWindow() == self.target.handle:
            try:
                self.focus(self.terminal)
            except _SwitchDenied:
                # Returning to the prompt is optional. Never lose a result or
                # repeat an action just because Windows kept the app in front.
                print("Switch back to the JARVIS window with Alt+Tab.")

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

    def _nodes(self, *, page_only=False):
        root = self.api.ElementFromHandle(self.target.handle)
        if page_only and self.target.app in BROWSER_NAMES:
            # Chrome may initially expose only its toolbar. Never present those
            # controls as the contents of a form or read the address bar value.
            document = self.api.CreatePropertyCondition(
                self.u.UIA_ControlTypePropertyId, self.u.UIA_DocumentControlTypeId)
            for attempt in range(6):
                self.check()
                page = root.FindFirst(self.u.TreeScope_Descendants, document)
                if page and not page.CurrentIsOffscreen:
                    root = page
                    break
                if attempt < 5:
                    time.sleep(0.1)
            else:
                raise DesktopError("Windows can see the browser but not its page. "
                                   "Keep the page visible beside CMD and try again.")
        return root.FindAll(self.u.TreeScope_Descendants, self.api.ControlViewCondition)

    def _elements(self, *, page_only=False):
        nodes = self._nodes(page_only=page_only)
        for index in range(min(nodes.Length, 800)):
            self.check()
            try:
                node = nodes.GetElement(index)
                control = self._control(node)
            except (OSError, ValueError, TypeError, self.com_error):
                continue
            if control:
                yield control, node

    def observe(self, *, read_only=False, page_only=False):
        if read_only:
            return self._read_controls()
        self.focus(self.target)
        title = win32gui.GetWindowText(self.target.handle)
        controls = tuple(c for c, _ in self._elements(page_only=page_only))
        self._assert_target()
        if win32gui.GetWindowText(self.target.handle) != title:
            raise DesktopError("The window changed while I checked its controls.")
        return View(self.target, title, controls)

    def _read_controls(self):
        """Read labels through the approved window handle without moving focus."""
        try:
            title = self._read_window_title()
            controls = tuple(c for c, _ in self._elements(page_only=True)
                             if c.kind != "Text")
            if self._read_window_title() != title:
                raise DesktopError("The window changed. I discarded the control list.")
            return View(self.target, title, controls)
        except (win32gui.error, self.com_error, psutil.Error, OSError, ValueError) as error:
            raise DesktopError("I couldn't read the control labels. Keep the app visible and try again.") from error

    def observe_form(self):
        """Read writable fields locally. Keep values out of general desktop views."""
        self.focus(self.target)
        title = win32gui.GetWindowText(self.target.handle)
        controls, values = [], {}
        for control, node in self._elements(page_only=True):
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

    @_physical_pixels()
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
        with _physical_pixels():
            # The UIA provider can scale its rectangle for the calling thread.
            # Read it in the same context used by WindowFromPoint.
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
        # Count the same controls as "list controls". Browser title bars can
        # have overlapping bounds and their Close buttons aren't on the page.
        nodes = self._nodes(page_only=True)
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

    def _read_window_title(self):
        """Validate the foreground and selected windows before and after a read."""
        self.check()
        target = self.target
        if (_window(target.handle) != target or not _visible(target.handle)
                or _window(win32gui.GetForegroundWindow()) != (self.terminal or target)):
            raise DesktopError("The window changed. Keep the selected app open and try again.")
        return win32gui.GetWindowText(target.handle)

    def _check_capture_privacy(self):
        if self.terminal:
            # GetFocusedElement would describe CMD. Conservatively exclude any
            # password field in the selected window without reading its value.
            root = self.api.ElementFromHandle(self.target.handle)
            password = self.api.CreatePropertyCondition(self.u.UIA_IsPasswordPropertyId, True)
            if root.FindFirst(self.u.TreeScope_Subtree, password):
                raise DesktopError("I won't capture a background window containing a password field.")
        elif self.api.GetFocusedElement().CurrentIsPassword:
            raise DesktopError("I won't capture a window while a password field is active.")

    def screenshot(self):
        """Read one approved window by handle, even when CMD stays in front."""
        from PIL import ImageGrab
        stage = "verify the selected window"
        try:
            title = self._read_window_title()
            stage = "check the window for password fields"
            self._check_capture_privacy()
            stage = "capture the selected window"
            if self._read_window_title() != title:
                raise DesktopError("The window changed before capture. Please try again.")
            with ExitStack() as cleanup:
                image = cleanup.enter_context(ImageGrab.grab(window=self.target.handle))
                if image.getbbox() is None:
                    if self._read_window_title() != title:
                        raise DesktopError("The selected window changed. Please try again.")
                    image = cleanup.enter_context(_render_window(self.target.handle))
                if self._read_window_title() != title:
                    raise DesktopError("The window changed during capture. I discarded the image.")
                if image.getbbox() is None:
                    raise DesktopError("Windows returned a blank image. Bring the app forward and try again.")
                image.thumbnail((1280, 900))
                data = io.BytesIO()
                image.save(data, format="PNG")
                return data.getvalue()
        except (win32gui.error, self.com_error, psutil.Error, OSError, ValueError) as error:
            raise DesktopError(f"I couldn't {stage}. Keep the app visible and try again.") from error

    def _pattern(self, node, name):
        pointer = node.GetCurrentPattern(getattr(self.u, "UIA_" + name + "PatternId"))
        if pointer:
            return pointer.QueryInterface(getattr(self.u, "IUIAutomation" + name + "Pattern"))
        return None

    @_physical_pixels()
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
                # Chromium publishes the new accessibility value asynchronously.
                # Poll the same field and never repeat a write, even on timeout.
                for attempt in range(21):
                    self._assert_target()
                    if (win32gui.GetWindowText(view.window.handle) != view.title
                            or node.CurrentIsPassword or tuple(node.GetRuntimeId()) != control.runtime_id):
                        raise DesktopError("The window or field changed. Please check the last entry.")
                    if pattern.CurrentValue == value:
                        return
                    if attempt < 20:
                        time.sleep(0.05)
                raise DesktopError("I sent the text once but couldn't verify it. Check the field before retrying.")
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
