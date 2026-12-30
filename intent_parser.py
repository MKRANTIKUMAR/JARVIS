import json
import re
import ollama

from config import MODEL_NAME

ALLOWED_INTENTS = {
    "find_file", "move_file", "copy_file", "rename_file", "delete_file",
    "find_and_move_file", "open_application", "close_application",
    "create_folder", "set_volume", "change_volume", "mute", "unmute",
    "set_brightness", "change_brightness", "web_search", "weather",
    "chat", "unknown",
}

PARSER_SYSTEM_PROMPT = """
You are the intent parser for a local Windows personal assistant called JARVIS.

Your ONLY job is to understand the user's request and return ONE valid JSON object.
Do not perform actions. Do not answer the user. Do not add Markdown.

Allowed intents:
find_file, move_file, copy_file, rename_file, delete_file,
find_and_move_file, open_application, close_application, create_folder,
set_volume, change_volume, mute, unmute, set_brightness, change_brightness,
web_search, weather, chat, unknown

Return exactly this structure:
{
  "intent": "one_allowed_intent",
  "file_name": null,
  "file_type": null,
  "time_reference": null,
  "source": null,
  "destination": null,
  "new_name": null,
  "app_name": null,
  "percent": null,
  "delta": null,
  "query": null,
  "location": null,
  "folder_name": null
}

Rules:
- Use null when an entity is not present.
- file_type should normally be an extension such as ".py", ".pdf", ".txt".
- time_reference may be "today", "yesterday", "this morning", "last night", "this week", or "last week".
- source and destination should preserve the user's intended locations.
- For move_file/copy_file: put the exact file name in file_name, and the target folder in destination.
- For rename_file: put the old exact file name in file_name and the requested new filename in new_name.
- For delete_file: put the exact target filename in file_name. Never delete unless the calling program asks for confirmation.
- For open_application/close_application: put only the application name in app_name, without phrases like "for me" or "please".
- For create_folder: put the folder's intended name or path in folder_name.
- For web_search: put the actual search topic in query, excluding phrases like "search the web for".
- Use find_and_move_file only when the user asks you to locate a file based on context (for example, when it was downloaded) and then move that file.
- A straightforward command with an exact filename should still be classified correctly; do not require the word "file" if the action and target are clear.
- percent is an integer from 0 to 100 when a specific percentage is requested.
- delta is an integer such as 10 or -10 when the user asks to increase/decrease something by an amount.
- For "find the Python file I downloaded yesterday", use find_file with file_type ".py" and time_reference "yesterday" if no move is requested.
- For "find the Python file I downloaded yesterday and move it to Python practice", use find_and_move_file.
- Never invent a filename, location, application, percentage, or other entity.
"""


def _extract_json(text):
    text = str(text).strip()
    try:
        return json.loads(text)
    except json.JSONDecodeError:
        pass
    match = re.search(r"\{.*\}", text, flags=re.DOTALL)
    if not match:
        return None
    try:
        return json.loads(match.group(0))
    except json.JSONDecodeError:
        return None


def _clean_value(value):
    if value is None:
        return None
    if isinstance(value, str):
        value = value.strip()
        return value if value else None
    return value


def _validate_intent(data):
    if not isinstance(data, dict):
        return None
    intent = data.get("intent")
    if not isinstance(intent, str) or intent not in ALLOWED_INTENTS:
        return None

    result = {
        "intent": intent,
        "file_name": _clean_value(data.get("file_name")),
        "file_type": _clean_value(data.get("file_type")),
        "time_reference": _clean_value(data.get("time_reference")),
        "source": _clean_value(data.get("source")),
        "destination": _clean_value(data.get("destination")),
        "new_name": _clean_value(data.get("new_name")),
        "app_name": _clean_value(data.get("app_name")),
        "percent": data.get("percent"),
        "delta": data.get("delta"),
        "query": _clean_value(data.get("query")),
        "location": _clean_value(data.get("location")),
        "folder_name": _clean_value(data.get("folder_name")),
    }

    for key, value in result.items():
        if key not in ("percent", "delta") and value is not None and not isinstance(value, str):
            return None

    for key in ("percent", "delta"):
        value = result[key]
        if value is not None:
            if isinstance(value, bool) or not re.fullmatch(r"[+-]?\d{1,3}", str(value)):
                return None
            try:
                result[key] = int(value)
            except (TypeError, ValueError):
                result[key] = None

    if result["percent"] is not None:
        result["percent"] = max(0, min(100, result["percent"]))

    if result["file_type"]:
        file_type = str(result["file_type"]).strip().lower()
        if file_type and not file_type.startswith("."):
            file_type = "." + file_type
        result["file_type"] = file_type

    return result


def parse_intent(user_text):
    """Convert a natural-language request into a validated intent dictionary."""
    if not user_text or not str(user_text).strip():
        return None

    prompt = f"User request:\n{str(user_text).strip()}\n\nReturn only the JSON object."

    try:
        response = ollama.chat(
            model=MODEL_NAME,
            format="json",
            think=False,
            messages=[
                {"role": "system", "content": PARSER_SYSTEM_PROMPT},
                {"role": "user", "content": prompt},
            ],
        )
        content = response["message"]["content"]
        return _validate_intent(_extract_json(content))
    except Exception as error:
        print(f"Intent parser error: {error}")
        return None


if __name__ == "__main__":
    print("JARVIS Intent Parser Test")
    print("Type a natural-language command.")
    print("Type 'exit' to stop.\n")
    while True:
        text = input("You: ").strip()
        if text.lower() == "exit":
            break
        result = parse_intent(text)
        if result is None:
            print("Parser: Could not parse the request.\n")
        else:
            print(json.dumps(result, indent=2))
            print()
