"""Shared JARVIS settings. Keep the existing folder names on this computer."""
import os
from pathlib import Path

BASE_DIR = Path(__file__).resolve().parent
MODEL_NAME = os.getenv("JARVIS_MODEL", "qwen3:4b")
WHISPER_CACHE = BASE_DIR / "whisper_cache" / "hub"
DEFAULT_CITY = os.getenv("JARVIS_CITY", "Hyderabad")
MEMORY_PATH = BASE_DIR / "conversations.sqlite3"


def locations():
    home = Path.home()
    folders = {
        name.lower(): home / name
        for name in ("Desktop", "Downloads", "Documents", "Music", "Videos",
                     "Pictures", "Gallery")
    }
    folders.update({
        "capstone reports": Path(os.getenv("JARVIS_REPORTS", str(Path(BASE_DIR.anchor) / "CAPSTONE REPORTS"))),
        "jarvis": BASE_DIR,
        "python practice": home / "Python practice",
    })
    return folders


def resolve_destination(destination):
    value = os.path.expandvars(os.path.expanduser(str(destination).strip().strip('"')))
    key = value.lower().removeprefix("my ").removesuffix(" folder")
    return str(locations().get(key, value))
