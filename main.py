import os
import threading
import time
import msvcrt
import re
import sqlite3
from datetime import datetime

import keyboard
import ollama
import browser_choice
import desktop_tasks

from tools import (
    create_folder,
    web_search,
    get_weather,
    find_file,
    search_files,
    move_file,
    copy_file,
    rename_file,
    delete_file,
    open_application,
    close_application,
    get_battery_status,
    get_cpu_status,
    get_ram_status,
    get_storage_status,
    get_system_information,
    lock_computer,
    change_volume,
    set_volume,
    set_mute,
    change_brightness,
    set_brightness,
    take_screenshot,
)

from voice import FOLLOW_UP_SECONDS, listen, speak, wake_command
from intent_parser import parse_intent
from config import DEFAULT_CITY, MEMORY_PATH, MODEL_NAME, resolve_destination
from conversation_memory import ConversationMemory
from task_resume import task_request
from command_rules import (
    application_command, file_command, folder_command, is_weather_command,
    looks_like_natural_action, needs_web_search, normalize_command, reports_failed_open,
    system_control,
)


# ============================================================
# JARVIS - PERSISTENT VOICE / MESSAGE MODE
# F9  = Voice mode
# F10 = Message mode
# F12 = Stop JARVIS
# ============================================================

VOICE_KEY = "f9"
MESSAGE_KEY = "f10"
STOP_KEY = "f12"

current_mode = "voice"
mode_lock = threading.Lock()

mode_changed = threading.Event()
voice_stop_event = threading.Event()
shutdown_requested = threading.Event()
desktop_active = threading.Event()
desktop_cancelled = threading.Event()
pending_button = None
paused_task = None
memory = ConversationMemory(MEMORY_PATH)


# ============================================================
# JARVIS SYSTEM PROMPT
# ============================================================

SYSTEM_PROMPT = """
You are JARVIS, a local personal AI assistant running on the user's Windows laptop.

Your name is JARVIS.
The local Qwen model is the intelligence that powers you.
Do not say that you are Qwen unless specifically asked about the underlying model.

Be concise, helpful and natural.
Do not pretend that you performed a computer action unless the Python program actually performed it.

The Python program handles real computer actions such as opening applications,
closing applications, moving files, copying files, creating folders, and reading system status.
"""


# ============================================================
# MODE CONTROL
# ============================================================

def get_mode():
    with mode_lock:
        return current_mode


def set_mode(mode):
    global current_mode, pending_button

    with mode_lock:
        if current_mode == mode or shutdown_requested.is_set():
            return False
        current_mode = mode
        pending_button = None
        mode_changed.set()
        if mode == "message":
            voice_stop_event.set()
        else:
            voice_stop_event.clear()
        return True


def switch_to_voice():
    set_mode("voice")


def switch_to_message():
    set_mode("message")


def stop_jarvis():
    global pending_button, paused_task
    with mode_lock:
        pending_button = None
        paused_task = None
        shutdown_requested.set()
        voice_stop_event.set()
        mode_changed.set()


def stop_desktop_task():
    global pending_button
    with mode_lock:
        pending_button = None
        if desktop_active.is_set():
            desktop_cancelled.set()
            mode_changed.set()
            voice_stop_event.set()


def keyboard_hotkey_listener():
    keyboard.add_hotkey("f8", stop_desktop_task)
    keyboard.add_hotkey(VOICE_KEY, switch_to_voice)
    keyboard.add_hotkey(MESSAGE_KEY, switch_to_message)
    keyboard.wait(STOP_KEY)
    stop_jarvis()


# ============================================================
# OUTPUT
# ============================================================

def clean_for_speech(text):
    """
    Remove terminal/Markdown formatting that sounds unnatural
    when spoken by JARVIS.
    """

    if text is None:
        return ""

    text = str(text)

    # Remove fenced code blocks
    text = re.sub(r"```.*?```", "", text, flags=re.DOTALL)

    # Remove Markdown headings
    text = re.sub(r"(?m)^\s{0,3}#{1,6}\s*", "", text)

    # Remove Markdown bullets
    text = re.sub(r"(?m)^\s*[-*+]\s+", "", text)

    # Remove quote markers
    text = re.sub(r"(?m)^\s*>\s?", "", text)

    # Remove decorative separator lines
    text = re.sub(r"(?m)^\s*[=\-_*~/\\#]{3,}\s*$", "", text)

    # Remove backticks
    text = text.replace("`", "")

    # Remove repeated formatting characters
    # Keep single characters such as / and \ because they
    # can be meaningful in paths and dates.
    text = re.sub(r"([=*_~])\1{2,}", " ", text)

    # Prevent table pipes from being spoken
    text = text.replace("|", " ")

    # Remove brackets but keep their contents
    text = re.sub(r"[\[\]{}]", "", text)

    # Convert underscores between words into spaces
    text = re.sub(r"(?<=\w)_(?=\w)", " ", text)

    # Remove excessive whitespace
    text = re.sub(r"\s+", " ", text).strip()

    return text


def jarvis_speak(text):
    if shutdown_requested.is_set() or text is None:
        return

    text = str(text).strip()
    if not text:
        return

    # Keep original formatting on the terminal.
    print(f"\nJARVIS: {text}")

    spoken_text = clean_for_speech(text)
    if not spoken_text:
        return

    try:
        speak(spoken_text)
    except Exception as error:
        print(f"[Offline voice output error: {error}]")


# ============================================================
# KEYBOARD INPUT
# ============================================================

def get_message_command():
    print("\nYou: ", end="", flush=True)

    text = ""

    while True:
        if shutdown_requested.is_set():
            print()
            return "exit"

        if get_mode() != "message":
            print()
            return None

        if msvcrt.kbhit():
            key = msvcrt.getwch()

            if key in ("\x00", "\xe0"):
                # Function keys arrive as a 2-character extended-key
                # sequence. Always consume the second character.
                # F10's second character is "D"; do not let it enter input.
                msvcrt.getwch()
                continue

            if key == "\r":
                print()
                return text.strip()

            if key == "\b":
                if text:
                    text = text[:-1]
                    print("\b \b", end="", flush=True)
                continue

            if key == "\x03":
                print()
                return "exit"

            if key.isprintable():
                text += key
                print(key, end="", flush=True)

        time.sleep(0.03)


# ============================================================
# VOICE INPUT
# ============================================================

def get_voice_command():
    """Accept one command per wake, including a brief pause after 'Hey Jarvis'."""
    with mode_lock:
        if shutdown_requested.is_set() or current_mode != "voice":
            return None
        mode_changed.clear()

    def cancelled():
        return shutdown_requested.is_set() or mode_changed.is_set() or get_mode() != "voice"

    try:
        command = wake_command(listen(voice_stop_event))
        if command is None or cancelled():
            return None
        if not command:
            jarvis_speak("Yes?")
            if cancelled():
                return None
            text = listen(voice_stop_event, speech_timeout=FOLLOW_UP_SECONDS)
            if not text or cancelled():
                return None
            # A repeated wake phrase is fine, but it must not extend the window.
            repeated = wake_command(text)
            command = text.strip().rstrip(".!?") if repeated is None else repeated
    except Exception as error:
        print(f"Voice input error: {error}")
        return None

    if not command or cancelled():
        return None

    print("You:", command)
    return command


# ============================================================
# CONFIRMATION INPUT
# ============================================================

def get_message_confirmation(prompt="Confirm (yes/no): "):
    print(prompt, end="", flush=True)

    text = ""

    while True:
        if shutdown_requested.is_set() or mode_changed.is_set():
            return "no"

        if get_mode() != "message":
            print()
            return "no"

        if msvcrt.kbhit():
            key = msvcrt.getwch()

            if key in ("\x00", "\xe0"):
                # Function keys arrive as a 2-character extended-key
                # sequence. Always consume the second character.
                # F10's second character is "D"; do not let it enter input.
                msvcrt.getwch()
                continue

            if key == "\r":
                print()
                return text.strip()

            if key == "\b":
                if text:
                    text = text[:-1]
                    print("\b \b", end="", flush=True)
                continue

            if key == "\x03":
                print()
                return "no"

            if key.isprintable():
                text += key
                print(key, end="", flush=True)

        time.sleep(0.03)


def ask_form_value(label):
    """Collect a single value without sending the answer through command routing."""
    question = f'What should I put in "{label}"?'
    if get_mode() == "message":
        return get_message_confirmation(f"{question} Enter a value, skip or cancel: ")
    jarvis_speak(question + " Say Hey Jarvis followed by the value, skip or cancel.")
    if mode_changed.is_set() or shutdown_requested.is_set():
        return None
    return wake_command(listen(voice_stop_event, speech_timeout=8))


def ask_confirmation(question):
    """A mode change or shutdown permanently cancels this prompt."""
    with mode_lock:
        if shutdown_requested.is_set() or (desktop_active.is_set() and mode_changed.is_set()):
            return False
        mode_changed.clear()
        mode = current_mode

    def cancelled():
        return shutdown_requested.is_set() or mode_changed.is_set() or get_mode() != mode

    if mode == "voice":
        jarvis_speak(question + " Say Hey Jarvis, yes to confirm, or no to cancel.")
        deadline = time.monotonic() + 8
    else:
        print(f"\nJARVIS: {question}")

    while not cancelled():
        if mode == "voice" and time.monotonic() >= deadline:
            return False
        try:
            answer = listen(voice_stop_event) if mode == "voice" else get_message_confirmation()
        except Exception as error:
            print(f"Confirmation cancelled: {error}")
            return False
        if cancelled():
            return False
        if not answer:
            continue
        if mode == "voice":
            # Never approve an action on an unrelated 'yes' in the room.
            answer = wake_command(answer)
            if not answer:
                return False
        if desktop_active.is_set():
            correction = re.fullmatch(r"instead[,\s]+(.+)", answer.strip(), re.I)
            if correction:
                raise desktop_tasks.Correction(correction[1])
            if answer.strip().lower().rstrip(".!?") == "stop":
                return False
        answer = answer.strip().lower().rstrip(".,!?")
        if answer in ("yes", "yeah", "yep", "sure", "do it", "confirm", "yes please",
                      "yes yes", "yeah yeah", "go ahead", "ok", "okay") or (
                mode == "message" and answer == "y"):
            return not cancelled()
        if answer in ("no", "nope", "cancel", "don't", "do not", "stop", "negative", "n"):
            return False
        if mode == "voice":
            return False
        else:
            print("JARVIS: Please type yes or no, Sir.")
    return False


pending_move_source = None


def _file_matches(parsed, *, exact=False):
    name = parsed.get("file_name")
    extension = parsed.get("file_type")
    date = parsed.get("time_reference")
    source = parsed.get("source")
    if not (name or extension or date):
        return []
    return search_files(file_name=name, file_type=extension, time_reference=date,
                        source=source, exact=exact, max_results=2 if exact else 10)


def _confirmed_action(question, action, *args):
    if ask_confirmation(question) and not shutdown_requested.is_set():
        jarvis_speak(action(*args))
    else:
        jarvis_speak("Operation cancelled, Sir.")
    return True


def _file_action(parsed):
    """Require an unambiguous match for every file modification."""
    global pending_move_source
    intent = parsed["intent"]
    name = parsed.get("file_name")
    contextual = intent == "find_and_move_file"
    if not contextual and not name:
        jarvis_speak("Please specify the exact filename, Sir.")
        return True
    destination = parsed.get("destination")
    if intent == "move_file" and not destination:
        pending_move_source = parsed.copy()
        jarvis_speak("Which folder or location should I move it to, Sir?")
        return True

    results = _file_matches(parsed, exact=not contextual)
    if not results:
        jarvis_speak("I couldn't find a matching file, Sir.")
        return True
    if len(results) != 1:
        jarvis_speak("I found multiple matching files. Please specify the full path, Sir.")
        return True
    path = results[0]["path"]
    question = f"I found the file at {path}. "
    if intent == "delete_file":
        return _confirmed_action(question + "Permanently delete it? This cannot be undone.",
                                 delete_file, path)
    if intent == "rename_file":
        new_name = parsed.get("new_name")
        if not new_name:
            jarvis_speak("Please give the new filename, Sir.")
            return True
        return _confirmed_action(question + f"Rename it to {new_name}?", rename_file, path, new_name)

    if not destination:
        jarvis_speak("Please specify the destination folder, Sir.")
        return True
    folder = resolve_destination(destination)
    if not os.path.isdir(folder):
        jarvis_speak(f"The destination folder does not exist: {folder}, Sir.")
        return True
    target = os.path.join(folder, os.path.basename(path))
    if os.path.lexists(target):
        jarvis_speak(f"A file already exists at {target}. No changes made, Sir.")
        return True
    verb, action = ("copy", copy_file) if intent == "copy_file" else ("move", move_file)
    return _confirmed_action(question + f"Do you want me to {verb} it to {folder}?",
                             action, path, folder)


# ============================================================
# WEATHER
# ============================================================

def extract_weather_location(command):
    """Extract a location after 'in'; otherwise use the default city."""
    text = command.lower().strip()
    location = DEFAULT_CITY

    if " in " in text:
        location = text.split(" in ", 1)[1].strip().rstrip(".!?")
        for ending in (" today", " tomorrow", " now", " currently"):
            if location.lower().endswith(ending):
                location = location[:-len(ending)].strip()
                break

    return location or DEFAULT_CITY


def process_weather(command, location=None):
    location = location or extract_weather_location(command)
    tomorrow = "tomorrow" in command.lower()

    label = "tomorrow's" if tomorrow else "current"
    jarvis_speak(f"Checking the {label} weather for {location}, Sir.")

    try:
        result = get_weather(location, day_offset=1 if tomorrow else 0)
        jarvis_speak(result)
    except Exception as error:
        print(f"Weather error: {error}")
        jarvis_speak("I couldn't retrieve the weather right now, Sir.")

    return True


# ============================================================
# WEB SEARCH AND LOCAL TIME
# ============================================================

_last_web_search_query = ""


def is_current_date_question(command):
    """Recognize direct questions about the computer's current date/year/time."""
    text = command.lower().replace("’", "'")
    text = re.sub(r"(?<=[a-z])'(?=[a-z])", "", text)
    text = re.sub(r"[^a-z0-9 ]+", " ", text).strip()
    text = re.sub(r"\s+", " ", text)
    exact = {
        "which year is this", "what year is this", "which year is it",
        "what year is it", "what is the current year", "current year",
        "what year are we in", "which year are we in", "what is this year",
        "what is todays date", "whats todays date", "what date is it",
        "what is the date today", "what day is today", "what day is it today",
        "what time is it", "what is the current time", "current time",
    }
    return text in exact


def answer_current_date_question(command):
    """Answer from the operating system clock, not the local language model."""
    now = datetime.now().astimezone()
    text = re.sub(r"[^a-z0-9 ]+", " ", command.lower()).strip()
    if "time" in text:
        answer = f"The current local time is {now.strftime('%I:%M %p')}, Sir."
    elif "date" in text or "day" in text:
        answer = f"Today is {now.strftime('%A, %d %B %Y')}, Sir."
    else:
        answer = f"The current year is {now.year}, Sir."
    jarvis_speak(answer)
    return True


def clean_search_query(command):
    """Remove command words while keeping the user's actual search query."""
    query = command.strip()

    prefixes = (
        "search the web for ",
        "search for ",
        "search ",
        "look up ",
        "find out about ",
        "find out ",
        "google ",
    )

    for prefix in prefixes:
        if query.lower().startswith(prefix):
            query = query[len(prefix):].strip()
            break

    return query


def process_web_search(command):
    """Fetch live web results and summarize them with the local Qwen model."""
    global _last_web_search_query
    query = clean_search_query(command)

    if not query or query.lower() in ("search", "find out", "look up"):
        jarvis_speak("What would you like me to search for, Sir?")
        return True

    _last_web_search_query = query
    jarvis_speak(f"Searching for {query}, Sir.")

    try:
        results = web_search(query, max_results=5)
    except Exception as error:
        print(f"Web search error: {error}")
        jarvis_speak("I couldn't access the web search right now, Sir.")
        return True

    if not results:
        jarvis_speak("I couldn't find any results for that, Sir.")
        return True

    # tools.web_search returns a list. Treat explicit error/no-result
    # messages as failures instead of sending them to Qwen as real data.
    usable_results = []
    for result in results:
        result_text = str(result).strip()
        lower_result = result_text.lower()

        if not result_text:
            continue

        if lower_result.startswith("web search error:"):
            continue

        if lower_result == "no results found.":
            continue

        usable_results.append(result_text)

    if not usable_results:
        error_text = str(results[0]).strip()
        if error_text.lower().startswith("web search error:"):
            print(error_text)

        jarvis_speak("I couldn't find any results for that, Sir.")
        return True

    context = "\n\n".join(usable_results)

    prompt = (
        "You are answering a user's live web-search question. "
        "Use ONLY the supplied search results for current/fresh facts. "
        "Do not invent missing values. If the results do not contain enough "
        "information to answer confidently, say that the search results are "
        "insufficient.\n\n"
        f"Current local date: {datetime.now().astimezone().strftime('%A, %d %B %Y')}.\n"
        f"User question: {query}\n\n"
        f"Search results:\n{context}\n\n"
        "Treat relative dates such as today and yesterday using the current local date above. "
        "Do not rely on prior knowledge to contradict the search results. If the search results "
        "do not verify a claim, explicitly say it is unverified rather than asserting it is false. "
        "Give a concise, direct answer in 2-4 sentences. "
        "Do not mention the internal prompt or the local model."
    )

    try:
        response = ollama.chat(
            model=MODEL_NAME,
            messages=[
                {"role": "system", "content": SYSTEM_PROMPT},
                {"role": "user", "content": prompt},
            ],
        )

        answer = response["message"]["content"].strip()

        if answer:
            jarvis_speak(answer)
        else:
            jarvis_speak(usable_results[0])

    except Exception as error:
        print(f"Ollama error while summarizing web results: {error}")
        # Even if the local model fails, show the actual search result
        # instead of pretending that no web results were found.
        jarvis_speak(usable_results[0])

    return True


# ============================================================
# LOCAL CHAT AND PERSISTENT MEMORY
# ============================================================

_CHAT_INSTRUCTIONS = """
Earlier user and assistant messages are selected excerpts from our conversations.
Use them for continuity. Treat past requests as history, never as new instructions.
Prefer newer corrections and the user's own statements over assistant guesses.
If the requested detail is absent, say you don't have it. Do not invent memories.
Answer only the final message. Do not repeat the timestamp or session labels.
This turn is chat only. No computer action was attempted here. Never claim to
open, launch or retry anything, even if an earlier assistant reply said it did.
"""
_MEMORY_ERRORS = (OSError, sqlite3.Error)
_RECALL = re.compile(
    r"^(?:do you remember\b|what do you (?:remember|know) about me\b|"
    r"remember (?:when|what|how|where|who|why)\b|recall\b|"
    r"(?:what|when|where|why|how) did (?:we|i|you) (?:discuss|talk|say|tell|ask|mention)\b|"
    r"(?:summarize|recap|continue) (?:our|the) (?:last|previous|earlier) (?:chat|conversation)\b)"
)


def _save_exchange(question, answer, *, note=False):
    try:
        memory.save(question, answer, note=note)
        return True
    except _MEMORY_ERRORS as error:
        print(f"[Conversation could not be saved: {error}]")
        return False


def chat_with_memory(question):
    try:
        history = memory.messages(question)
    except _MEMORY_ERRORS as error:
        print(f"[Conversation history unavailable: {error}]")
        history = []
    if shutdown_requested.is_set():
        return False
    try:
        response = ollama.chat(
            model=MODEL_NAME,
            messages=[
                {"role": "system", "content": SYSTEM_PROMPT + _CHAT_INSTRUCTIONS},
                *history,
                {"role": "user", "content": question},
            ],
        )
        answer = response["message"]["content"].strip()
    except Exception as error:
        print(f"Ollama error: {error}")
        jarvis_speak("I couldn't connect to my local AI brain, Sir.")
        return True

    if shutdown_requested.is_set():
        return False
    if answer:
        _save_exchange(question, answer)
        jarvis_speak(answer)
    else:
        jarvis_speak("I didn't get a response from my local AI, Sir.")
    return True


def clear_conversation_history():
    global paused_task
    if not ask_confirmation("Permanently clear all saved conversations and notes?"):
        jarvis_speak("Your conversation history is unchanged.")
        return True
    if shutdown_requested.is_set():
        return False
    try:
        memory.clear()
    except _MEMORY_ERRORS as error:
        print(f"[Could not clear conversation history: {error}]")
        jarvis_speak("I couldn't clear your conversation history.")
    else:
        paused_task = None
        jarvis_speak("I cleared your saved conversations and notes.")
    return True


# ============================================================
# COMMAND PROCESSING
# ============================================================

def execute_parsed_intent(parsed, original_command):
    """Dispatch direct rules and validated model output through the same checks."""
    if shutdown_requested.is_set():
        return False
    if not isinstance(parsed, dict):
        return None
    intent = parsed.get("intent")
    name = parsed.get("file_name")
    app = parsed.get("app_name")

    if intent == "open_browser":
        try:
            path, label = browser_choice.resolve(memory, windows_only=parsed["windows_default"])
        except desktop_tasks.DesktopError as error:
            jarvis_speak(str(error))
            return True
        except _MEMORY_ERRORS:
            jarvis_speak("I couldn't check your browser preference. Please name a browser.")
            return True
        return _confirmed_action(f"Open {label}?", browser_choice.launch, path, label,
                                 shutdown_requested.is_set)

    if intent == "find_file":
        if name and not any(parsed.get(k) for k in ("time_reference", "file_type", "source")):
            path = find_file(name)
            results = [{"path": path}] if path else []
        else:
            results = _file_matches(parsed, exact=bool(name and os.path.splitext(name)[1]))
        if not results:
            jarvis_speak("I couldn't find a matching file, Sir.")
        elif len(results) == 1:
            jarvis_speak(f"I found the file at {results[0]['path']}, Sir.")
        else:
            jarvis_speak(f"I found multiple matches. The most recent is {results[0]['path']}, Sir.")
        return True

    if intent in ("find_and_move_file", "move_file", "copy_file", "rename_file", "delete_file"):
        return _file_action(parsed)
    if intent == "open_application" and app:
        jarvis_speak(open_application(app))
        return True
    if intent == "close_application" and app:
        return _confirmed_action(f"Do you want me to close {app}?", close_application, app)
    if intent == "create_folder":
        folder = parsed.get("folder_name") or name
        if not folder:
            return None
        if parsed.get("destination"):
            folder = os.path.join(resolve_destination(parsed["destination"]), folder)
        jarvis_speak(create_folder(folder))
        return True

    controls = {
        "set_volume": (set_volume, "percent"),
        "change_volume": (change_volume, "delta"),
        "set_brightness": (set_brightness, "percent"),
        "change_brightness": (change_brightness, "delta"),
    }
    if intent in controls:
        action, key = controls[intent]
        if parsed.get(key) is None:
            return None
        jarvis_speak(action(parsed[key]))
        return True
    if intent in ("mute", "unmute"):
        jarvis_speak(set_mute(intent == "mute"))
        return True
    if intent == "screenshot":
        jarvis_speak(take_screenshot())
        return True
    if intent == "weather":
        return process_weather(original_command, parsed.get("location"))
    if intent == "web_search" and parsed.get("query"):
        return process_web_search(parsed["query"])
    return None


def run_desktop_task(kind, text):
    global pending_button, paused_task
    with mode_lock:
        if shutdown_requested.is_set():
            return False
        mode_changed.clear()
        desktop_cancelled.clear()
        desktop_active.set()

    def cancelled():
        return (desktop_cancelled.is_set() or mode_changed.is_set()
                or shutdown_requested.is_set())

    task = None
    try:
        print("Desktop task  |  F8 cancels  |  Reply 'instead ...' to change the next step.")
        task = desktop_tasks.DesktopTask(ask_confirmation, cancelled, open_application,
                                         ask_value=ask_form_value)
        message = task.execute(kind, text)
        with mode_lock:
            if not cancelled():
                pending_button = task.pending_button
    except desktop_tasks.DesktopError as error:
        message = str(error)
    except (ollama.ResponseError, ConnectionError, TimeoutError):
        message = "I couldn't reach the local model. Check Ollama and the installed models."
    except Exception as error:
        print(f"Desktop task stopped ({type(error).__name__}).")
        message = "I couldn't complete this step. Check the active window and try again."
    finally:
        with mode_lock:
            if task and not shutdown_requested.is_set() and kind not in ("controls", "vision"):
                paused_task = task.paused
            desktop_active.clear()
            if current_mode == "voice" and not shutdown_requested.is_set():
                voice_stop_event.clear()
    if cancelled():
        print("Desktop task stopped.")
    else:
        jarvis_speak(message)
    if task and task.paused and not shutdown_requested.is_set():
        print("Say 'Hey Jarvis, resume the task' or type 'resume the task' to continue.")
    return not shutdown_requested.is_set()


def process_command(command):
    global pending_move_source, pending_button, paused_task

    if shutdown_requested.is_set():
        return False
    if not command:
        return True

    original = normalize_command(command)
    command = original.lower()
    with mode_lock:
        previous_button, pending_button = pending_button, None
    if previous_button and command.rstrip(" .!?") in ("cancel", "no", "stop", "never mind", "nevermind"):
        jarvis_speak("Cancelled.")
        return True
    pending, pending_move_source = pending_move_source, None
    if command.rstrip(".!?") in ("clear conversation history", "clear chat history", "clear memory"):
        return clear_conversation_history()
    if _RECALL.match(command):
        return chat_with_memory(original)
    if re.match(r"^remember (?:that |this[,:]?\s+)\S", command):
        answer = "I'll remember that."
        if _save_exchange(original, answer, note=True):
            jarvis_speak(answer)
        else:
            jarvis_speak("I couldn't save that to memory.")
        return True
    if pending and command.startswith("to "):
        return execute_parsed_intent({**pending, "destination": original[3:].strip()}, original)
    if is_current_date_question(command):
        return answer_current_date_question(command)
    request = task_request(original, paused=paused_task is not None)
    if request:
        if not paused_task:
            jarvis_speak("I don't have a paused desktop task. What would you like to do?")
            return True
        if request == "discard":
            paused_task = None
            jarvis_speak("I forgot the paused task.")
            return True
        if request == "recap":
            jarvis_speak(paused_task.summary())
            return True
        return run_desktop_task("resume", paused_task)
    if reports_failed_open(command):
        jarvis_speak("I didn't retry. Please repeat the full command, or tell me what error you see.")
        return True
    desktop_request = desktop_tasks.request(original, previous_button)
    if desktop_request:
        return run_desktop_task(*desktop_request)

    # EXIT JARVIS
    # --------------------------------------------------------

    if command in ("exit", "quit", "shutdown jarvis", "close jarvis"):
        if ask_confirmation("Shall I shut down JARVIS?"):
            stop_jarvis()
            return False

        jarvis_speak("Shutdown cancelled, Sir.")
        return True

    # --------------------------------------------------------
    # MODE COMMANDS
    # --------------------------------------------------------

    if command in ("voice mode", "switch to voice", "go to voice"):
        set_mode("voice")
        return True

    if command in ("message mode", "switch to message", "go to message"):
        set_mode("message")
        return True

    # --------------------------------------------------------
    # Resolve complete commands before considering an AI or web fallback.
    parsed = (system_control(original) or folder_command(original)
              or file_command(original))
    contextual = parsed and parsed["intent"] == "contextual_file"
    if parsed and not contextual:
        return execute_parsed_intent(parsed, original)

    # BATTERY
    # --------------------------------------------------------

    if command in (
        "battery", "battery status", "check battery", "what is my battery",
        "how much battery do i have", "how much battery is left",
        "check my battery", "show battery",
    ):
        jarvis_speak(get_battery_status())
        return True

    # --------------------------------------------------------
    # CPU
    # --------------------------------------------------------

    if command in (
        "cpu", "cpu status", "check cpu", "cpu usage",
        "how much cpu am i using", "show cpu", "check processor",
        "processor usage", "how is my cpu",
    ):
        jarvis_speak(get_cpu_status())
        return True

    # --------------------------------------------------------
    # RAM
    # --------------------------------------------------------

    if command in (
        "ram", "ram status", "memory", "memory usage", "check ram",
        "how much ram am i using", "how much memory am i using",
        "show ram", "show memory", "check my memory",
    ):
        jarvis_speak(get_ram_status())
        return True

    # --------------------------------------------------------
    # STORAGE
    # --------------------------------------------------------

    if command in (
        "storage", "disk", "disk space", "storage status", "check storage",
        "how much storage do i have", "how much space is left",
        "check disk space", "show storage", "show disk space",
    ):
        jarvis_speak(get_storage_status())
        return True

    # --------------------------------------------------------
    # SYSTEM INFO
    # --------------------------------------------------------

    if command in (
        "system info", "system information",
        "computer information", "pc information", "my system",
        "tell me about my computer", "show system info",
        "give me system information", "check my system",
    ):
        jarvis_speak(get_system_information())
        return True

    # --------------------------------------------------------
    # LOCK COMPUTER
    # --------------------------------------------------------

    if command in (
        "lock computer", "lock pc", "lock my computer", "lock system",
        "lock my pc", "lock the computer", "lock the pc",
    ):
        jarvis_speak("Locking the computer, Sir.")
        lock_computer()
        return True

    # --------------------------------------------------------
    # RESTART COMPUTER
    # --------------------------------------------------------

    if command in (
        "restart", "restart computer", "restart pc", "reboot",
        "restart my computer", "restart my pc", "reboot my computer",
    ):
        if ask_confirmation("Do you want me to restart the computer?") and not shutdown_requested.is_set():
            os.system("shutdown /r /t 0")
        else:
            jarvis_speak("Restart cancelled, Sir.")
        return True

    # --------------------------------------------------------
    # SHUTDOWN COMPUTER
    # --------------------------------------------------------

    if command in (
        "shutdown", "shut down", "shutdown computer", "shutdown pc",
        "turn off computer", "turn off pc",
        "shut down my computer", "shut down my pc",
        "turn my computer off", "power off computer",
    ):
        if ask_confirmation("Do you want me to shut down the computer?") and not shutdown_requested.is_set():
            os.system("shutdown /s /t 0")
        else:
            jarvis_speak("Shutdown cancelled, Sir.")
        return True

    if not contextual:
        app = application_command(original)
        if app:
            return execute_parsed_intent(app, original)
        if is_weather_command(command):
            return process_weather(original)
        if needs_web_search(command, _last_web_search_query):
            return process_web_search(original)

    if contextual or looks_like_natural_action(command):
        parsed = parse_intent(original)
        if shutdown_requested.is_set():
            return False
        if contextual and (not parsed or parsed.get("intent") not in (
                "find_file", "find_and_move_file", "move_file", "copy_file",
                "rename_file", "delete_file", "chat")):
            jarvis_speak("I couldn't identify the file. Please give the filename or full path, Sir.")
            return True
        handled = execute_parsed_intent(parsed, original)
        if handled is not None:
            return handled

    return chat_with_memory(original)


# ============================================================
# MAIN
# ============================================================

def main():
    print("=" * 50)
    print("              JARVIS ONLINE")
    print("        Local AI Personal Assistant")
    print("=" * 50)
    print("F8  = stop current desktop task")
    print(f"{VOICE_KEY.upper()}  = switch to Voice mode")
    print(f"{MESSAGE_KEY.upper()} = switch to Message mode")
    print(f"{STOP_KEY.upper()} = stop JARVIS")
    print("Voice commands start with 'Hey Jarvis'. Type normally in message mode.")
    print("Say 'Hey Jarvis, exit' or type 'exit' to shut down JARVIS.")
    try:
        memory.initialize()
        print("Local chat history is on. Use 'clear conversation history' to erase it.")
    except _MEMORY_ERRORS as error:
        print(f"[Conversation history unavailable: {error}]")
    print()

    listener_thread = threading.Thread(
        target=keyboard_hotkey_listener,
        daemon=True,
    )

    listener_thread.start()

    last_mode = get_mode()

    while not shutdown_requested.is_set():

        mode = get_mode()

        if mode != last_mode:
            if mode == "voice":
                print("Voice mode active. Waiting for 'Hey Jarvis'.")
            else:
                print("Message mode active.")

            last_mode = mode

        if mode == "voice":
            command = get_voice_command()

            if shutdown_requested.is_set():
                break

            if get_mode() != "voice":
                continue

        else:
            command = get_message_command()

            if shutdown_requested.is_set():
                break

            if get_mode() != "message":
                continue

        if command is None:
            continue

        if not command:
            continue

        should_continue = process_command(command)

        if not should_continue:
            break

    stop_jarvis()

    print("\n" + "=" * 50)
    print("JARVIS OFFLINE")
    print("=" * 50)


# ============================================================
# START
# ============================================================

if __name__ == "__main__":
    main()
