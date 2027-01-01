"""Resolve the user's browser locally without consulting browsing history."""
import ctypes
from ctypes import wintypes
from pathlib import Path
import re
import subprocess

from windows_access import BROWSER_NAMES, browser_path, DesktopError, wait_for_window


_PREFERENCE = re.compile(
    r"remember (?:that |this[,:]?\s+)"
    r"(?:my (?:(?:usual|normal|regular|preferred|favorite|favourite|default) )?(?:web )?browser is "
    r"|i (?:(?:normally|usually|always) )?(?:use|prefer) )"
    r"(?P<browser>(?:google )?chrome|(?:microsoft )?edge|(?:mozilla )?firefox|"
    r"brave|vivaldi|opera|(?:the )?windows default)"
    r"(?: browser| as my (?:default |preferred )?browser)?[.!]?", re.I)


def windows_default():
    """Ask the Windows shell for the effective HTTPS handler, then HTTP."""
    query = ctypes.WinDLL("shlwapi").AssocQueryStringW
    query.argtypes = (wintypes.DWORD, wintypes.DWORD, wintypes.LPCWSTR, wintypes.LPCWSTR,
                      wintypes.LPWSTR, ctypes.POINTER(wintypes.DWORD))
    query.restype = ctypes.c_long
    is_protocol, executable = 0x1000, 2  # ASSOCF_IS_PROTOCOL, ASSOCSTR_EXECUTABLE
    for scheme in ("https", "http"):
        path = ctypes.create_unicode_buffer(32768)
        size = wintypes.DWORD(len(path))
        if query(is_protocol, executable, scheme, "open", path, ctypes.byref(size)) != 0:
            continue
        candidate = Path(path.value)
        if candidate.is_absolute() and candidate.suffix.lower() == ".exe" and candidate.is_file():
            return candidate
    raise DesktopError("I couldn't identify the Windows default browser. Please name the browser to open.")


def resolve(memory, *, windows_only=False):
    """Return the exact executable and a human-readable label for confirmation."""
    note = None if windows_only else memory.latest_matching_note(_PREFERENCE)
    if note and not note["browser"].lower().endswith("windows default"):
        key = note["browser"].lower().split()[-1]
        if key == "edge":
            key = "msedge"
        try:
            path = Path(browser_path(key))
        except (DesktopError, OSError) as error:
            raise DesktopError(f"I couldn't locate your preferred browser, {BROWSER_NAMES[key]}. "
                               "Try 'open my Windows default browser'.") from error
        return path, f"{BROWSER_NAMES[key]}, your preferred browser"
    path = windows_default()
    name = BROWSER_NAMES.get(path.stem.lower(), path.stem)
    return path, f"{name}, your Windows default browser"


def launch(path, label, cancelled=None):
    try:
        subprocess.Popen([str(path)], shell=False)
    except OSError:
        return f"I couldn't start {label}."
    try:
        wait_for_window(path.stem.lower(), cancelled)
    except DesktopError:
        return f"I sent the launch request but couldn't verify {label} came to the front."
    return f"{label} is in front."
