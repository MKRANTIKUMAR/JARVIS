import os
import shutil
import subprocess
import ctypes
import psutil
import time
import json
import urllib.parse
import urllib.request

from config import DEFAULT_CITY, MEMORY_PATH, locations, resolve_destination


# Optional Windows system-control dependencies
try:
    from pycaw.pycaw import AudioUtilities, IAudioEndpointVolume
    from ctypes import POINTER, cast
    from comtypes import CLSCTX_ALL
    PYCAW_AVAILABLE = True
except Exception:  # Optional COM initialization can also fail on restricted desktops.
    PYCAW_AVAILABLE = False


try:
    from PIL import ImageGrab
    PIL_AVAILABLE = True
except ImportError:
    PIL_AVAILABLE = False


# =================================================
# SYSTEM CONTROL
# =================================================

def _get_audio_endpoint():
    """Return the Windows default playback endpoint volume controller.

    Supports both newer and older pycaw APIs. Newer pycaw versions expose
    EndpointVolume directly on the AudioDevice object; older versions require
    COM Activate().
    """
    if not PYCAW_AVAILABLE:
        return None

    try:
        speakers = AudioUtilities.GetSpeakers()

        # Newer pycaw API
        endpoint = getattr(speakers, "EndpointVolume", None)
        if endpoint is not None:
            return endpoint

        # Older pycaw API
        activate = getattr(speakers, "Activate", None)
        if activate is None:
            return None

        interface = activate(
            IAudioEndpointVolume._iid_,
            CLSCTX_ALL,
            None,
        )
        return cast(interface, POINTER(IAudioEndpointVolume))

    except Exception:
        return None


def get_volume():
    """Return master volume as an integer percentage."""
    try:
        endpoint = _get_audio_endpoint()
        if endpoint is None:
            return None
        return round(endpoint.GetMasterVolumeLevelScalar() * 100)
    except Exception:
        return None


def set_volume(percent):
    """Set Windows master volume to 0-100 percent."""
    try:
        percent = max(0, min(100, int(percent)))
        endpoint = _get_audio_endpoint()
        if endpoint is None:
            return "Volume control is unavailable. Please install pycaw and comtypes."

        endpoint.SetMasterVolumeLevelScalar(percent / 100.0, None)
        endpoint.SetMute(0, None)
        return f"Volume set to {percent}%."
    except Exception as e:
        return f"Could not set the volume: {e}"


def change_volume(delta):
    """Increase or decrease master volume by a percentage-point step."""
    try:
        current = get_volume()
        if current is None:
            return "Volume control is unavailable. Please install pycaw and comtypes."

        target = max(0, min(100, current + int(delta)))
        return set_volume(target)
    except Exception as e:
        return f"Could not change the volume: {e}"


def set_mute(muted):
    """Explicitly set Windows master mute state."""
    try:
        endpoint = _get_audio_endpoint()
        if endpoint is None:
            return "Mute control is unavailable. Please install pycaw and comtypes."
        endpoint.SetMute(1 if muted else 0, None)
        return "Volume muted." if muted else "Volume unmuted."
    except Exception as e:
        return f"Could not change mute state: {e}"


def toggle_mute():
    """Toggle Windows master mute state."""
    try:
        endpoint = _get_audio_endpoint()
        if endpoint is None:
            return "Mute control is unavailable. Please install pycaw and comtypes."

        muted = bool(endpoint.GetMute())
        endpoint.SetMute(0 if muted else 1, None)
        return "Volume unmuted." if muted else "Volume muted."
    except Exception as e:
        return f"Could not change mute state: {e}"


def get_brightness():
    """Return the primary display brightness percentage when available."""
    try:
        import screen_brightness_control as sbc

        values = sbc.get_brightness()
        if isinstance(values, list):
            return round(float(values[0])) if values else None
        return round(float(values))
    except Exception:
        return None


def set_brightness(percent):
    """Set display brightness to 0-100 percent."""
    try:
        import screen_brightness_control as sbc

        percent = max(0, min(100, int(percent)))
        sbc.set_brightness(percent)
        return f"Brightness set to {percent}%."
    except Exception as e:
        return f"Could not set the brightness: {e}"


def change_brightness(delta):
    """Increase or decrease display brightness."""
    try:
        current = get_brightness()
        if current is None:
            return "Brightness control is unavailable on this display."
        target = max(0, min(100, current + int(delta)))
        return set_brightness(target)
    except Exception as e:
        return f"Could not change the brightness: {e}"


def take_screenshot():
    """Capture all visible screens and save the image in Pictures/JARVIS/Screenshots."""
    if not PIL_AVAILABLE:
        return "Screenshot is unavailable. Please install Pillow."

    try:
        home = os.path.expanduser("~")
        folder = os.path.join(home, "Pictures", "JARVIS", "Screenshots")
        os.makedirs(folder, exist_ok=True)

        filename = time.strftime("screenshot_%Y%m%d_%H%M%S.png")
        path = os.path.join(folder, filename)

        image = ImageGrab.grab(all_screens=True)
        image.save(path)
        return f"Screenshot saved to {path}"
    except Exception as e:
        return f"Could not take the screenshot: {e}"


# =================================================
# FILE MANAGEMENT
# =================================================

def _is_chat_database(path):
    """Keep the live SQLite store and journals out of ordinary file actions."""
    name = os.path.basename(path).casefold()
    if not name.startswith(MEMORY_PATH.name.casefold()):
        return False
    folder = os.path.dirname(os.path.abspath(path))
    return os.path.normcase(os.path.realpath(folder)) == os.path.normcase(str(MEMORY_PATH.parent))


def _copy_exclusive(source, target):
    # Exclusive creation protects against another process creating the same
    # target between confirmation and the start of the copy.
    with open(source, "rb") as src, open(target, "xb") as dst:
        shutil.copyfileobj(src, dst)
    shutil.copystat(source, target)


def move_file(source, destination):
    if not os.path.isfile(source):
        return f"File not found: {source}"
    if not os.path.isdir(destination):
        return f"Destination folder not found: {destination}"

    target = os.path.join(destination, os.path.basename(source))
    try:
        if os.path.lexists(target):
            return f"File already exists: {target}"
        try:
            # On Windows rename fails if the destination already exists.
            os.rename(source, target)
        except OSError as error:
            if getattr(error, "winerror", None) != 17:  # ERROR_NOT_SAME_DEVICE
                raise
            _copy_exclusive(source, target)
            os.remove(source)
        return f"File moved successfully to {target}"
    except Exception as e:
        return f"Could not move the file: {e}"


def copy_file(source, destination):
    """Copy without replacing another file."""
    if not os.path.isfile(source):
        return f"File not found: {source}"

    if os.path.isdir(destination):
        destination = os.path.join(destination, os.path.basename(source))
    try:
        _copy_exclusive(source, destination)
        return f"File copied successfully to {destination}"
    except FileExistsError:
        return f"File already exists: {destination}"
    except Exception as e:
        return f"Could not copy the file: {e}"


def rename_file(source, new_name):
    if not os.path.isfile(source):
        return f"File not found: {source}"

    try:
        if not new_name or new_name in (".", "..") or os.path.basename(new_name) != new_name or ":" in new_name:
            return "Please give a filename without a folder path."
        destination = os.path.join(os.path.dirname(source), new_name)

        if os.path.exists(destination):
            return f"A file with the name {new_name} already exists."

        os.rename(source, destination)
        return f"File renamed successfully to {destination}"

    except Exception as e:
        return f"Could not rename the file: {e}"


def delete_file(file_path):
    if not os.path.isfile(file_path):
        return f"File not found: {file_path}"

    try:
        os.remove(file_path)
        return f"File deleted successfully: {file_path}"

    except Exception as e:
        return f"Could not delete the file: {e}"


def create_folder(folder_path):
    try:
        os.makedirs(folder_path, exist_ok=True)
        return f"Folder created: {folder_path}"

    except Exception as e:
        return f"Could not create folder: {e}"


def find_file(filename):
    """Look up a supplied path or search for an exact filename."""
    filename = str(filename).strip().strip('"')
    if not filename:
        return None
    expanded = os.path.expandvars(os.path.expanduser(filename))
    if os.path.isfile(expanded) and not _is_chat_database(expanded):
        return os.path.abspath(expanded)
    if os.path.dirname(expanded):
        return None  # A missing explicit path must not match elsewhere.

    home = os.path.abspath(os.path.expanduser("~"))
    target_name = filename
    target_lower = filename.casefold()
    priority_roots = locations().values()

    # Normalize and deduplicate roots; ignore folders that do not exist.
    roots = []
    seen = set()
    for root in priority_roots:
        root = os.path.abspath(os.path.expandvars(os.path.expanduser(root)))
        key = os.path.normcase(root)
        if key not in seen and os.path.isdir(root):
            seen.add(key)
            roots.append(root)

    # FAST PATH: check the top level of every common folder before any walk.
    # This avoids recursively scanning Desktop/Downloads before checking
    # Documents for files such as binarysearch.cpp.
    for root in roots:
        candidate = os.path.join(root, target_name)
        if os.path.isfile(candidate) and not _is_chat_database(candidate):
            return os.path.abspath(candidate)

    skip_dirs = {
        "whisper_cache", "$recycle.bin", "temp", "tmp", "__pycache__", "appdata",
        "node_modules", ".git", ".cache", ".venv", "venv", "env",
        ".env", "site-packages", "resources",
    }

    # Recursive search for a specific exact filename.
    def walk_for_file(root, excluded_dirs=None):
        excluded = skip_dirs | {name.casefold() for name in (excluded_dirs or set())}
        try:
            for dirpath, dirnames, filenames in os.walk(root, topdown=True):
                dirnames[:] = [d for d in dirnames if d.casefold() not in excluded]
                for fname in filenames:
                    if fname.casefold() == target_lower:
                        path = os.path.join(dirpath, fname)
                        if not _is_chat_database(path):
                            return os.path.abspath(path)
        except (PermissionError, OSError):
            # Continue searching other roots when a folder is inaccessible.
            pass
        return None

    # Search personal folders in the existing priority order.
    for root in roots:
        result = walk_for_file(root)
        if result:
            return result

    # Final fallback: search the rest of the profile but prune common roots
    # that were already searched recursively, preventing a second full scan.
    if os.path.isdir(home):
        excluded_roots = set()
        home_norm = os.path.normcase(home)
        for root in roots:
            try:
                if os.path.commonpath([home_norm, os.path.normcase(root)]) == home_norm:
                    relative = os.path.relpath(root, home)
                    if relative != os.curdir and not relative.startswith(os.pardir):
                        excluded_roots.add(relative.split(os.sep)[0])
            except (ValueError, OSError):
                continue

        result = walk_for_file(home, excluded_roots)
        if result:
            return result

    return None


# =================================================
# NATURAL-LANGUAGE FILE SEARCH
# =================================================

def search_files(file_name=None, file_type=None, time_reference=None, source=None,
                 max_results=20, *, exact=False):
    """Search common personal folders and remaining profile folders.

    Supported time filters: today, yesterday, this morning, last night,
    this week, and last week. Windows creation time is used as an
    approximation of when a file was downloaded or created.
    """
    try:
        max_results = max(1, int(max_results))
    except (TypeError, ValueError):
        max_results = 20

    home = os.path.abspath(os.path.expanduser("~"))
    priority_roots = locations().values()
    if file_name:
        explicit = os.path.expandvars(os.path.expanduser(str(file_name).strip().strip('"')))
        if os.path.dirname(explicit):
            if source:
                folder = os.path.abspath(resolve_destination(source))
                if os.path.normcase(folder) != os.path.normcase(os.path.abspath(os.path.dirname(explicit))):
                    return []
            source, file_name = os.path.split(os.path.abspath(explicit))
            exact = True
    if source:
        folder = resolve_destination(source)
        if not os.path.isdir(folder):
            return []
        priority_roots = [folder]

    # Keep only existing, unique roots.
    roots, seen_roots = [], set()
    for root in priority_roots:
        root = os.path.abspath(os.path.expandvars(os.path.expanduser(root)))
        key = os.path.normcase(root)
        if key not in seen_roots and os.path.isdir(root):
            seen_roots.add(key)
            roots.append(root)

    if file_type:
        file_type = str(file_type).strip().lower()
        if file_type and not file_type.startswith("."):
            file_type = "." + file_type
    name_query = os.path.basename(str(file_name).strip().strip('"')).casefold() if file_name else None

    now = time.time()
    local = time.localtime(now)
    today_start = time.mktime((local.tm_year, local.tm_mon, local.tm_mday, 0, 0, 0, 0, 0, -1))
    date_start = date_end = None
    ref = str(time_reference or "").strip().lower().replace("_", " ")
    if ref == "today":
        date_start, date_end = today_start, now
    elif ref == "yesterday":
        date_start, date_end = today_start - 86400, today_start
    elif ref == "this morning":
        date_start = today_start
        date_end = min(now, today_start + 12 * 3600)
    elif ref == "last night":
        # Approximate last night as 6 PM yesterday through midnight today.
        date_start, date_end = today_start - 6 * 3600, today_start
    elif ref == "this week":
        week_start = today_start - local.tm_wday * 86400
        date_start, date_end = week_start, now
    elif ref == "last week":
        week_start = today_start - local.tm_wday * 86400
        date_start, date_end = week_start - 7 * 86400, week_start

    skip_dirs = {
        "whisper_cache", "$recycle.bin", "temp", "tmp", "__pycache__", "appdata",
        "node_modules", ".git", ".cache", ".venv", "venv", "env",
        ".env", "site-packages", "resources",
    }
    if ref and date_start is None:
        return []
    results_by_path = {}
    searched_roots = set()

    def search_root(root, excluded_top_dirs=None):
        root = os.path.abspath(root)
        root_key = os.path.normcase(root)
        if root_key in searched_roots or not os.path.isdir(root):
            return
        searched_roots.add(root_key)
        excluded_top = {x.casefold() for x in (excluded_top_dirs or set())}
        try:
            for dirpath, dirnames, filenames in os.walk(root, topdown=True):
                # On the profile fallback, prune top-level folders already searched.
                if os.path.normcase(os.path.abspath(dirpath)) == os.path.normcase(home):
                    dirnames[:] = [d for d in dirnames if d.casefold() not in excluded_top]
                dirnames[:] = [] if source and exact else [d for d in dirnames if d.casefold() not in skip_dirs]
                for fname in filenames:
                    lower = fname.casefold()
                    if name_query and (lower != name_query if exact else name_query not in lower):
                        continue
                    if file_type and not lower.endswith(file_type):
                        continue
                    path = os.path.abspath(os.path.join(dirpath, fname))
                    if _is_chat_database(path):
                        continue
                    try:
                        created = os.path.getctime(path)
                    except (PermissionError, OSError):
                        continue
                    if date_start is not None and not (date_start <= created < date_end):
                        continue
                    key = os.path.normcase(path)
                    results_by_path[key] = {
                        "path": path, "name": fname, "created_time": created
                    }
                    # Exact matches only need to establish uniqueness. For date
                    # searches, inspect all roots before selecting the newest.
                    if exact and len(results_by_path) >= max_results:
                        return
        except (PermissionError, OSError):
            return

    for root in roots:
        search_root(root)
        if exact and len(results_by_path) >= max_results:
            break

    # Search other profile folders without rewalking the common roots.
    if not source and (not exact or len(results_by_path) < max_results) and os.path.isdir(home):
        excluded_top = set()
        home_norm = os.path.normcase(home)
        for root in roots:
            try:
                if os.path.commonpath([home_norm, os.path.normcase(root)]) == home_norm:
                    rel = os.path.relpath(root, home)
                    if rel != os.curdir and not rel.startswith(os.pardir):
                        excluded_top.add(rel.split(os.sep)[0])
            except (ValueError, OSError):
                continue
        search_root(home, excluded_top_dirs=excluded_top)

    results = sorted(results_by_path.values(), key=lambda item: item["created_time"], reverse=True)
    return results[:max_results]


# =================================================
# WINDOWS START MENU APPLICATION SEARCH
# =================================================

def find_start_menu_app(app_name):
    app_name = app_name.lower().strip()

    try:
        command = [
            "powershell",
            "-NoProfile",
            "-Command",
            "Get-StartApps | Select-Object Name,AppID | ConvertTo-Json -Compress",
        ]

        result = subprocess.run(
            command,
            capture_output=True,
            text=True,
            timeout=10
        )

        if result.returncode != 0:
            return None

        output = result.stdout.strip()

        if not output:
            return None

        data = json.loads(output)

        entries = data if isinstance(data, list) else [data]
        candidates = []
        for entry in entries:
            name = entry["Name"].lower().strip()
            if name == app_name:
                return entry
            if name.startswith(app_name + " "):
                candidates.append(entry)
        return candidates[0] if len(candidates) == 1 else None

    except Exception:
        return None


# =================================================
# OPEN APPLICATION
# =================================================

def open_application(app_name):
    app_name = app_name.lower().strip()

    direct_apps = {
        "notepad": "notepad.exe",
        "calculator": "calc.exe",
        "calc": "calc.exe",
        "paint": "mspaint.exe",

        "file explorer": "explorer.exe",
        "explorer": "explorer.exe",

        "task manager": "taskmgr.exe",

        "command prompt": "cmd.exe",
        "cmd": "cmd.exe",

        "powershell": "powershell.exe",

        "snipping tool": "snippingtool.exe",

        "chrome": "chrome",
        "google chrome": "chrome",

        "edge": "msedge.exe",
        "microsoft edge": "msedge.exe",

        "firefox": "firefox.exe",

        "vs code": "code",
        "vscode": "code",
        "visual studio code": "code",
        "code": "code",

        "word": "winword.exe",
        "microsoft word": "winword.exe",

        "excel": "excel.exe",
        "microsoft excel": "excel.exe",

        "powerpoint": "powerpnt.exe",
        "microsoft powerpoint": "powerpnt.exe"
    }

    try:
        if app_name in direct_apps:
            executable = direct_apps[app_name]

            if app_name in ("chrome", "google chrome"):
                subprocess.Popen(
                    ["cmd", "/c", "start", "", "chrome"],
                    shell=False
                )

            elif app_name in (
                "vs code",
                "vscode",
                "visual studio code",
                "code"
            ):
                subprocess.Popen(
                    ["cmd", "/c", "start", "", "code"],
                    shell=False
                )

            else:
                subprocess.Popen(executable)

            return f"Opening {app_name}, Sir."

        app = find_start_menu_app(app_name)

        if app is None:
            return (
                f"I couldn't find '{app_name}' "
                f"in the Windows Start Menu, Sir."
            )

        app_id = app.get("AppID")
        found_name = app.get("Name")

        if not app_id:
            return (
                f"I found {found_name}, but Windows "
                f"did not provide an AppID, Sir."
            )

        subprocess.Popen([
            "explorer.exe",
            f"shell:AppsFolder\\{app_id}"
        ])

        return f"Opening {found_name}, Sir."

    except Exception as e:
        return f"Could not open {app_name}: {e}"


# =================================================
# DYNAMIC RUNNING-APPLICATION SEARCH
# =================================================

def _get_running_processes():
    processes = []

    for process in psutil.process_iter(["pid", "name", "exe"]):
        try:
            info = process.info
            name = info.get("name")

            if name:
                processes.append({
                    "pid": info.get("pid"),
                    "name": name,
                    "exe": info.get("exe") or ""
                })

        except (psutil.NoSuchProcess, psutil.AccessDenied):
            continue

    return processes


def _normalise_name(value):
    value = str(value).lower().strip()

    return value.removesuffix(".exe")


# Only exact executable names may be closed. A document title is not an
# application identity, and a partial name can match unrelated processes.
_PROCESS_NAMES = {
    "google chrome": "chrome", "microsoft edge": "msedge", "edge": "msedge",
    "msedge": "msedge", "file explorer": "explorer", "windows explorer": "explorer",
    "vs code": "code", "visual studio code": "code", "vscode": "code",
    "word": "winword", "microsoft word": "winword", "microsoft excel": "excel",
    "powerpoint": "powerpnt", "microsoft powerpoint": "powerpnt",
    "paint": "mspaint", "task manager": "taskmgr", "command prompt": "cmd",
    "snipping tool": "snippingtool", "epic games": "epicgameslauncher",
    "microsoft teams": "ms-teams", "teams": "ms-teams",
    "calculator": "calculatorapp", "calc": "calculatorapp",
}


def _find_process_by_name(app_name):
    name = _normalise_name(app_name)
    requested = _PROCESS_NAMES.get(name, name)
    if not requested:
        return []
    return [item for item in _get_running_processes()
            if _normalise_name(item["name"]) == requested]


def close_application(app_name):
    matches = _find_process_by_name(app_name)
    if not matches:
        return f"I couldn't find a running application named '{app_name}', Sir."

    closed = 0
    for item in matches:
        try:
            process = psutil.Process(item["pid"])
            if process.name().casefold() != item["name"].casefold():
                continue
            process.terminate()
            process.wait(timeout=3)
            closed += 1
        except (psutil.Error, OSError):
            continue
    if closed == len(matches):
        return f"{app_name} closed successfully, Sir."
    return f"Closed {closed} of {len(matches)} matching processes for {app_name}."


# =================================================
# BATTERY INFORMATION
# =================================================

def get_battery_status():
    try:
        battery = psutil.sensors_battery()

        if battery is None:
            return "Battery information is not available, Sir."

        percentage = battery.percent
        charging = "charging" if battery.power_plugged else "not charging"

        return (
            f"Battery is at {percentage:.0f}% "
            f"and is {charging}, Sir."
        )

    except Exception as e:
        return f"Could not read battery status: {e}"


# =================================================
# CPU INFORMATION
# =================================================

def get_cpu_status():
    try:
        usage = psutil.cpu_percent(interval=1)
        cores = psutil.cpu_count(logical=False)
        threads = psutil.cpu_count(logical=True)

        return (
            f"CPU usage is {usage:.1f}%. "
            f"You have {cores} physical cores "
            f"and {threads} logical processors, Sir."
        )

    except Exception as e:
        return f"Could not read CPU information: {e}"


# =================================================
# RAM INFORMATION
# =================================================

def get_ram_status():
    try:
        memory = psutil.virtual_memory()

        total = memory.total / (1024 ** 3)
        used = memory.used / (1024 ** 3)
        available = memory.available / (1024 ** 3)
        percentage = memory.percent

        return (
            f"RAM usage is {percentage:.1f}%. "
            f"{used:.1f} GB used out of {total:.1f} GB. "
            f"{available:.1f} GB is available, Sir."
        )

    except Exception as e:
        return f"Could not read RAM information: {e}"


# =================================================
# STORAGE INFORMATION
# =================================================

def get_storage_status():
    try:
        disk = psutil.disk_usage(os.path.expanduser("~"))

        total = disk.total / (1024 ** 3)
        used = disk.used / (1024 ** 3)
        free = disk.free / (1024 ** 3)
        percentage = disk.percent

        return (
            f"Storage usage is {percentage:.1f}%. "
            f"{used:.1f} GB used out of {total:.1f} GB. "
            f"{free:.1f} GB is free, Sir."
        )

    except Exception as e:
        return f"Could not read storage information: {e}"


# =================================================
# COMPLETE SYSTEM INFORMATION
# =================================================

def get_system_information():
    try:
        cpu = psutil.cpu_percent(interval=1)
        memory = psutil.virtual_memory()
        disk = psutil.disk_usage(os.path.expanduser("~"))
        battery = psutil.sensors_battery()

        ram_total = memory.total / (1024 ** 3)
        ram_used = memory.used / (1024 ** 3)
        disk_total = disk.total / (1024 ** 3)
        disk_free = disk.free / (1024 ** 3)

        battery_text = f"{battery.percent:.0f}%" if battery else "Not available"

        return (
            "\n"
            "===== JARVIS SYSTEM REPORT =====\n"
            f"CPU Usage: {cpu:.1f}%\n"
            f"RAM: {ram_used:.1f} / {ram_total:.1f} GB ({memory.percent:.1f}%)\n"
            f"Storage Free: {disk_free:.1f} GB / {disk_total:.1f} GB\n"
            f"Battery: {battery_text}\n"
            f"CPU Cores: {psutil.cpu_count(logical=False)}\n"
            f"Logical Processors: {psutil.cpu_count(logical=True)}\n"
            "================================\n"
        )

    except Exception as e:
        return f"Could not generate system report: {e}"


# =================================================
# LOCK COMPUTER
# =================================================

def lock_computer():
    try:
        ctypes.windll.user32.LockWorkStation()
        return "Computer locked, Sir."

    except Exception as e:
        return f"Could not lock the computer: {e}"


# =================================================
# WEATHER
# =================================================

WEATHER_CODES = {
    0: "Clear sky",
    1: "Mainly clear",
    2: "Partly cloudy",
    3: "Overcast",
    45: "Fog",
    48: "Depositing rime fog",
    51: "Light drizzle",
    53: "Moderate drizzle",
    55: "Dense drizzle",
    56: "Light freezing drizzle",
    57: "Dense freezing drizzle",
    61: "Slight rain",
    63: "Moderate rain",
    65: "Heavy rain",
    66: "Light freezing rain",
    67: "Heavy freezing rain",
    71: "Slight snow",
    73: "Moderate snow",
    75: "Heavy snow",
    77: "Snow grains",
    80: "Slight rain showers",
    81: "Moderate rain showers",
    82: "Violent rain showers",
    85: "Slight snow showers",
    86: "Heavy snow showers",
    95: "Thunderstorm",
    96: "Thunderstorm with slight hail",
    99: "Thunderstorm with heavy hail",
}


def _weather_code_description(code):
    try:
        return WEATHER_CODES.get(int(code), "Unknown conditions")
    except (TypeError, ValueError):
        return "Unknown conditions"


def _open_json(url):
    """Fetch JSON with one short retry for temporary server/network failures."""
    request = urllib.request.Request(
        url,
        headers={"User-Agent": "JARVIS-local-assistant/1.0"},
    )
    last_error = None
    for attempt in range(2):
        try:
            with urllib.request.urlopen(request, timeout=8) as response:
                return json.loads(response.read().decode("utf-8"))
        except Exception as error:
            last_error = error
            # A single quick retry is useful for transient 5xx/connection failures.
            if attempt == 0:
                time.sleep(0.35)
    raise last_error


def _get_weather_wttr(location=DEFAULT_CITY, day_offset=0):
    """Fallback weather source used when Open-Meteo is temporarily unavailable."""
    safe_location = urllib.parse.quote(str(location).strip() or DEFAULT_CITY, safe="")
    data = _open_json(f"https://wttr.in/{safe_location}?format=j1")
    current_items = data.get("current_condition") or []
    forecast_items = data.get("weather") or []
    if not current_items or not forecast_items:
        raise ValueError("Fallback weather provider returned incomplete data")

    current = current_items[0]
    index = max(0, min(int(day_offset), len(forecast_items) - 1))
    forecast = forecast_items[index]
    forecast_hours = forecast.get("hourly") or [{}]
    description_items = current.get("weatherDesc") or forecast_hours[0].get("weatherDesc") or []
    condition = description_items[0].get("value", "Unknown conditions") if description_items else "Unknown conditions"
    hourly = forecast.get("hourly") or []
    rain_values = []
    for hour in hourly:
        try:
            rain_values.append(int(hour.get("chanceofrain", 0)))
        except (TypeError, ValueError):
            pass
    rain_chance = max(rain_values) if rain_values else "N/A"
    place_text = str(location).strip() or "the requested location"

    if index == 0:
        current_text = (
            f"Current weather in {place_text} (fallback source):\n"
            f"Temperature: {current.get('temp_C', 'N/A')}°C\n"
            f"Condition: {condition}\n"
            f"Feels like: {current.get('FeelsLikeC', 'N/A')}°C\n"
            f"Humidity: {current.get('humidity', 'N/A')}%\n"
            f"Wind: {current.get('windspeedKmph', 'N/A')} km/h\n"
        )
    else:
        current_text = f"Weather forecast for {place_text} on {forecast.get('date', 'tomorrow')} (fallback source):\n"

    return (
        current_text
        + f"Forecast: {condition}\n"
        + f"High: {forecast.get('maxtempC', 'N/A')}°C\n"
        + f"Low: {forecast.get('mintempC', 'N/A')}°C\n"
        + f"Maximum precipitation probability: {rain_chance}%\n"
        + f"Forecast date: {forecast.get('date', 'unknown date')}\n"
        + "Source: wttr.in"
    )


def _geocode_location(location):
    params = urllib.parse.urlencode({
        "name": location,
        "count": 1,
        "language": "en",
        "format": "json",
    })
    data = _open_json(f"https://geocoding-api.open-meteo.com/v1/search?{params}")
    results = data.get("results") or []
    if not results:
        return None

    place = results[0]
    return {
        "name": place.get("name") or location,
        "admin1": place.get("admin1") or "",
        "country": place.get("country") or "",
        "latitude": place["latitude"],
        "longitude": place["longitude"],
        "timezone": place.get("timezone") or "auto",
    }


def _get_weather_open_meteo(location=DEFAULT_CITY, day_offset=0):
    """Get current/today/tomorrow weather directly from Open-Meteo."""
    location = str(location).strip() or DEFAULT_CITY
    place = _geocode_location(location)

    if not place:
        return f"I couldn't find weather data for {location}, Sir."

    params = urllib.parse.urlencode({
        "latitude": place["latitude"],
        "longitude": place["longitude"],
        "current": "temperature_2m,relative_humidity_2m,apparent_temperature,weather_code,wind_speed_10m",
        "daily": "weather_code,temperature_2m_max,temperature_2m_min,precipitation_probability_max",
        "timezone": "auto",
        "forecast_days": 2,
        "temperature_unit": "celsius",
        "wind_speed_unit": "kmh",
    })

    data = _open_json(f"https://api.open-meteo.com/v1/forecast?{params}")
    current = data.get("current", {})
    daily = data.get("daily", {})
    times = daily.get("time", [])

    index = max(0, min(int(day_offset), len(times) - 1)) if times else 0
    date_text = times[index] if times else "unknown date"

    name = place["name"]
    admin = place["admin1"]
    country = place["country"]
    location_text = ", ".join(x for x in (name, admin, country) if x)

    if index == 0:
        current_text = (
            f"Current weather in {location_text}:\n"
            f"Temperature: {current.get('temperature_2m', 'N/A')}°C\n"
            f"Condition: {_weather_code_description(current.get('weather_code'))}\n"
            f"Feels like: {current.get('apparent_temperature', 'N/A')}°C\n"
            f"Humidity: {current.get('relative_humidity_2m', 'N/A')}%\n"
            f"Wind: {current.get('wind_speed_10m', 'N/A')} km/h\n\n"
        )
    else:
        current_text = f"Weather forecast for {location_text} on {date_text}:\n"

    max_temp = daily.get("temperature_2m_max", [None])[index]
    min_temp = daily.get("temperature_2m_min", [None])[index]
    rain_probability = daily.get("precipitation_probability_max", [None])[index]
    weather_code = daily.get("weather_code", [None])[index]

    return (
        current_text +
        f"Forecast: {_weather_code_description(weather_code)}\n"
        f"High: {max_temp}°C\n"
        f"Low: {min_temp}°C\n"
        f"Maximum precipitation probability: {rain_probability}%\n"
        f"Forecast date: {date_text}\n"
        f"Source: Open-Meteo"
    )

def get_weather(location=DEFAULT_CITY, day_offset=0):
    """Try Open-Meteo first, then use wttr.in if the primary service fails."""
    try:
        return _get_weather_open_meteo(location, day_offset)
    except Exception as primary_error:
        try:
            return _get_weather_wttr(location, day_offset)
        except Exception as fallback_error:
            raise RuntimeError(
                f"Primary weather source failed ({primary_error}); "
                f"fallback weather source failed ({fallback_error})"
            ) from fallback_error


# =================================================
# WEB SEARCH
# =================================================

def web_search(query, max_results=5):
    """Search DuckDuckGo and return clean result text for JARVIS."""
    query = str(query).strip()

    if not query:
        return ["Web search error: empty search query."]

    try:
        # New package name is ``ddgs``. Keep compatibility with the
        # older package name that is already installed on this project.
        try:
            from ddgs import DDGS
        except ImportError:
            from duckduckgo_search import DDGS

        results = []

        # Do NOT pass a custom ``headers`` argument here. Recent versions
        # of the search package do not require it, and some versions reject
        # that constructor argument. That was causing the search function
        # to fall into the error path even though DDGS().text() works.
        try:
            with DDGS() as ddgs:
                search_results = ddgs.text(
                    query,
                    max_results=max_results,
                    region="in-en",
                    safesearch="moderate",
                )

                for item in search_results:
                    title = str(item.get("title", "")).strip()
                    body = str(item.get("body", "")).strip()
                    href = str(item.get("href", "")).strip()

                    if not title and not body:
                        continue

                    result_text = f"Title: {title}\nSummary: {body}"
                    if href:
                        result_text += f"\nSource: {href}"

                    results.append(result_text)

                    if len(results) >= max_results:
                        break

        except TypeError:
            # Compatibility fallback for package versions that do not
            # accept one of the optional search arguments.
            with DDGS() as ddgs:
                for item in ddgs.text(query, max_results=max_results):
                    title = str(item.get("title", "")).strip()
                    body = str(item.get("body", "")).strip()
                    href = str(item.get("href", "")).strip()

                    if not title and not body:
                        continue

                    result_text = f"Title: {title}\nSummary: {body}"
                    if href:
                        result_text += f"\nSource: {href}"

                    results.append(result_text)

                    if len(results) >= max_results:
                        break

        if results:
            return results

        return ["No results found."]

    except Exception as e:
        return [f"Web search error: {e}"]
