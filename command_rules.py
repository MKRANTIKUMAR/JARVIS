"""Side-effect-free rules shared by typed and spoken commands."""
import re

APP_ALIASES = {
    "google chrome": "chrome",
    "chrome": "chrome",
    "microsoft edge": "edge",
    "edge": "edge",
    "firefox": "firefox",

    "notepad": "notepad",
    "calculator": "calculator",
    "calc": "calculator",
    "paint": "paint",
    "file explorer": "file explorer",
    "windows explorer": "file explorer",
    "explorer": "file explorer",

    "settings": "settings",
    "control panel": "control panel",
    "task manager": "task manager",
    "command prompt": "command prompt",
    "cmd": "command prompt",
    "powershell": "powershell",
    "snipping tool": "snipping tool",

    "word": "word",
    "microsoft word": "word",
    "excel": "excel",
    "microsoft excel": "excel",
    "powerpoint": "powerpoint",
    "microsoft powerpoint": "powerpoint",

    "vs code": "vs code",
    "visual studio code": "vs code",
    "vscode": "vs code",
    "code": "vs code",

    "whatsapp": "whatsapp",
    "discord": "discord",
    "spotify": "spotify",
    "telegram": "telegram",
    "zoom": "zoom",
    "teams": "teams",
    "microsoft teams": "teams",
    "outlook": "outlook",

    "steam": "steam",
    "epic games": "epic games",
    "epic": "epic games",

    "antigravity": "antigravity",
    "antigravity ide": "antigravity ide",

    "photos": "photos",
    "camera": "camera",
}



def normalize_command(command):
    """Remove conversational wrappers while preserving filename and query case."""
    text = str(command).strip()
    text = re.sub(
        r"^(?:(?:(?:hey,?\s+)?jarvis|please|(?:can|could|would|will) you)[,\s]+)+",
        "", text, flags=re.I,
    )
    return re.sub(r"(?:,?\s+(?:please|for me))[.!?]*$", "", text, flags=re.I).strip()


_QUOTED_TASK = re.compile(r"""(?:["“](.+)["”]|['‘](.+)['’])[.!?]*""")


def unquote_task(text):
    """Unwrap a pasted desktop instruction without changing quotes inside it."""
    quoted = _QUOTED_TASK.fullmatch(text)
    return normalize_command(quoted[1] or quoted[2]) if quoted else text


_BROWSER_REQUEST = re.compile(
    r"(?:(?:i want (?:you )?to|i'd like (?:you )?to|kindly) )?"
    r"(?:open(?: up)?|launch|start|run|bring up|fire up|pull up) "
    r"(?:(?:my|the|a|whichever|whatever) )?"
    r"(?:(?P<choice>windows default|default|usual|normal|regular|preferred|favorite|favourite|go-to) )?"
    r"(?:(?:web|internet) )?browser"
    r"(?: (?:that |which )?i (?:(?:normally|usually|regularly|always|generally|typically) )?"
    r"(?:use(?: the most| most(?: often)?)?|prefer|browse with))?"
)


def reports_failed_open(command):
    """A short failure report doesn't authorize another launch."""
    text = " ".join(command.lower().replace("’", "'").split()).rstrip(".!?")
    return bool(re.fullmatch(
        r"(?:(?:it(?:'s)?|that|(?:the )?(?:app|browser)|(?:google )?chrome|(?:microsoft )?edge|firefox) )?"
        r"(?:still )?(?:(?:(?:is|was|has) )?not open(?:ed|ing)?|"
        r"(?:did not|didn'?t|won'?t) open|(?:isn'?t|wasn'?t|hasn'?t) open(?:ed|ing)?|"
        r"nothing (?:opened|happened))", text))


def application_command(command):
    text = command.lower().rstrip(".!?")
    browser_text = unquote_task(text).replace("’", "'").rstrip(".!?")
    browser = _BROWSER_REQUEST.fullmatch(" ".join(browser_text.split()))
    if browser:
        windows_default = browser["choice"] in ("windows default", "default")
        return {"intent": "open_browser", "windows_default": windows_default}
    if text in APP_ALIASES:
        return {"intent": "open_application", "app_name": APP_ALIASES[text]}
    match = re.fullmatch(
        r"(open up|open|launch|start|run|bring up|fire up|close down|close|quit|"
        r"terminate|kill|exit|shut|stop)\s+(.+)", text)
    if not match:
        return None
    verb, name = match.groups()
    close = verb in {"close down", "close", "quit", "terminate", "kill", "exit", "shut", "stop"}
    if name not in APP_ALIASES and verb not in ("open", "close"):
        return None
    if name in ("my browser", "my app"):
        return None
    return {"intent": "close_application" if close else "open_application",
            "app_name": APP_ALIASES.get(name, name)}


# Only whole commands trigger controls. Questions about a setting belong in chat.
_CONTROLS = {
    "mute": ("mute", "mute volume", "mute the volume", "mute sound", "mute my computer",
             "turn off the sound", "silence", "silence the computer"),
    "unmute": ("unmute", "unmute volume", "unmute the volume", "unmute sound",
               "turn sound back on", "turn the sound back on", "turn on the sound"),
    "screenshot": ("screenshot", "take screenshot", "take a screenshot", "capture screenshot",
                   "capture the screen", "snap the screen", "take a screen capture", "capture my screen"),
}
_ADJUSTMENTS = {
    ("volume", 10): ("volume up", "turn volume up", "make the volume louder",
                     "make volume louder", "volume higher", "louder"),
    ("volume", -10): ("volume down", "turn volume down", "make the volume quieter",
                      "make volume quieter", "volume lower", "quieter"),
    ("brightness", 10): ("brightness up", "make the screen brighter", "make my screen brighter",
                         "brightness higher", "brighten the screen"),
    ("brightness", -10): ("brightness down", "make the screen darker", "make my screen darker",
                          "brightness lower", "dim the screen"),
}


def system_control(command):
    text = command.lower().rstrip(".!?")
    for intent, phrases in _CONTROLS.items():
        if text in phrases:
            return {"intent": intent}
    for (control, delta), phrases in _ADJUSTMENTS.items():
        if text in phrases:
            return {"intent": "change_" + control, "delta": delta}
    match = re.fullmatch(
        r"(set|change|make|increase|raise|boost|turn up|decrease|lower|reduce|dim|turn down)"
        r"\s+(?:(?:the|my)\s+)?(?:screen\s+)?(volume|brightness)"
        r"(?:\s+(?:(to|by)\s+)?(\d{1,3})\s*(?:%|percent)?)?", text)
    if not match:
        return None
    verb, control, prep, number = match.groups()
    if prep == "to" or (verb in ("set", "make", "change") and prep != "by"):
        if number:
            return {"intent": "set_" + control, "percent": min(100, int(number))}
        return None
    sign = -1 if verb in ("decrease", "lower", "reduce", "dim", "turn down") else 1
    return {"intent": "change_" + control, "delta": sign * int(number or 10)}


_CONTEXT = re.compile(
    r"\b(?:i downloaded|i saved|i stored|i received|i created|today|yesterday|"
    r"this week|last week|this morning|last night|recently|the one i|that i|"
    r"which i|somewhere|most recent|latest file|my recent|that document)\b", re.I)
_FIND = re.compile(
    r"^(find|locate|search for|search|where can i find|where is|look for)\s+"
    r"((?:(?:the|a|my)\s+)?file\s+)?(.+)$", re.I)
_FILENAME = re.compile(r".+\.[a-z0-9]{1,12}$", re.I)


def _source_fields(target):
    parts = re.split(r"\s+from\s+", target, maxsplit=1, flags=re.I)
    return {"file_name": parts[0].strip().strip('"'),
            "source": parts[1].strip() if len(parts) == 2 else None}


def file_command(command):
    """Return a direct intent, a contextual request, or None for non-file input."""
    match = _FIND.fullmatch(command)
    if match:
        verb, explicit, target = match.groups()
        if verb.lower() == "find" and re.match(r"out(?:\s|$)", target, re.I):
            return None
        fields = _source_fields(target.rstrip(".!?"))
        filename = fields["file_name"]
        if verb.lower().startswith("search") and not explicit and re.match(
                r"(?:https?://|(?:reviews?|news|information|tutorials?) (?:of|on|about) )",
                target, re.I):
            return None
        if _FILENAME.fullmatch(filename) or "\\" in filename or "/" in filename:
            return {"intent": "find_file", **fields}
        if verb.lower().startswith("search") and not explicit:
            if not re.search(r"\b(?:files?|document|folder|pdf)\b", target, re.I):
                return None
        if _CONTEXT.search(target) or not explicit:
            return {"intent": "contextual_file"}
        return {"intent": "find_file", **fields}

    match = re.fullmatch(
        r"(move|cut|put|send|take|copy|duplicate|make a copy of|make copy of|"
        r"delete|remove|erase|get rid of|rename|change (?:the )?(?:file)?name of|call)"
        r"\s+(?:(?:the )?file\s+)?(.+)", command, re.I)
    if not match:
        return None
    verb, target = match.groups()
    verb = verb.lower()
    if verb in ("put", "send", "take") and not re.search(r"\s+(?:to|in|into)\s+", target, re.I):
        return None
    if _CONTEXT.search(target) and not re.search(r"\.[a-z0-9]{1,12}(?:\s|$)", target, re.I):
        return {"intent": "contextual_file"}
    if verb in ("delete", "remove", "erase", "get rid of"):
        return {"intent": "delete_file", **_source_fields(target)}
    if verb in ("rename", "call") or verb.startswith("change "):
        parts = re.split(r"\s+(?:to|as)\s+", target, maxsplit=1, flags=re.I)
        if len(parts) == 1 and verb == "call":
            parts = target.rsplit(" ", 1)
        if len(parts) != 2:
            return {"intent": "contextual_file"}
        return {"intent": "rename_file", **_source_fields(parts[0]),
                "new_name": parts[1].strip().strip('"')}
    copy = verb in ("copy", "duplicate", "make a copy of", "make copy of")
    parts = re.split(r"\s+(?:to|into)\s+", target, maxsplit=1, flags=re.I)
    if len(parts) == 1:
        parts = re.split(r"\s+in\s+", target, maxsplit=1, flags=re.I)
    return {"intent": "copy_file" if copy else "move_file", **_source_fields(parts[0]),
            "destination": parts[1].strip() if len(parts) == 2 else None}


def folder_command(command):
    match = re.fullmatch(
        r"(?:create|new|make) (?:a )?(?:folder|directory) (?:called |named )?(.+?)"
        r"(?: (?:on|in|inside) (?:my )?(desktop|downloads|documents))?", command, re.I)
    if match:
        name, location = match.groups()
        if not re.search(r" (?:for my|inside my|in my|that i) ", name, re.I):
            return {"intent": "create_folder", "folder_name": name.strip().strip('"'),
                    "destination": location}
    return None


def is_weather_command(command):
    return bool(re.search(r"\b(?:weather|temperature|rain|raining|humidity|forecast)\b",
                          command, re.I))


def looks_like_natural_action(command):
    return bool(re.match(
        r"^(?:(?:i want you to|i need you to|kindly|help me)\s+)?"
        r"(?:find|locate|look for|where is|where did i|move|put|send|copy|duplicate|"
        r"rename|change|delete|remove|erase|open|launch|start|close|quit|terminate|create|"
        r"make|increase|decrease|turn up|turn down|set|mute|unmute)\b", command, re.I))


SEARCH_TRIGGERS = (
    "what is the weather", "weather in ", "weather today", "current weather",
    "latest news", "news about ", "current price", "price of ",
    "cricket score", "live score", "stock price", "today's ",
    "what happened ", "latest ", "who won today", "results today",
    # Claims about launches, announcements and "is this true?" questions
    # often need fresh verification even when the user omits "recently".
    "launched ", "launches ", "unveiled ", "announced ", "released ",
    "introduced ", "rolled out ", "flying car", "is it true",
    "is that true", "really?", "right?", "isn't it",
)

# Questions about recent announcements, launches, releases, claims or events
# must be checked online instead of being answered from the local model's memory.
_RECENT_EVENT_PATTERN = re.compile(
    r"\b(today|yesterday|this morning|last night|just now|recently|this week|"
    r"in the last \d+ days?)\b.*\b(launch(?:ed|es)?|release(?:d|s)?|"
    r"announce(?:d|s|ment)?|unveil(?:ed|s)?|introduc(?:ed|es)|"
    r"happen(?:ed|s|ing)?|discover(?:ed|s)?|invent(?:ed|s)?|"
    r"win|won|resign(?:ed|s)?|acquir(?:ed|es)|buy|bought|sell|sold|"
    r"crash(?:ed|es)?|ban(?:ned|s)?|approve(?:d|s)?|launch|flying car)\b",
    flags=re.IGNORECASE,
)
_RECENT_EVENT_PATTERN_REVERSED = re.compile(
    r"\b(launch(?:ed|es)?|release(?:d|s)?|announce(?:d|s|ment)?|"
    r"unveil(?:ed|s)?|introduc(?:ed|es)|happen(?:ed|s|ing)?|discover(?:ed|s)?|"
    r"invent(?:ed|s)?|win|won|resign(?:ed|s)?|acquir(?:ed|es)|buy|bought|sell|sold|"
    r"crash(?:ed|es)?|ban(?:ned|s)?|approve(?:d|s)?|flying car)\b.*\b"
    r"(today|yesterday|this morning|last night|just now|recently|this week|"
    r"in the last \d+ days?)\b",
    flags=re.IGNORECASE,
)


def needs_web_search(command, previous_query=""):
    text = command.lower().strip()
    if text in ("search", "find out", "look up", "cricket") or text.startswith(
            ("search ", "find out ", "look up ", "google ")):
        return True
    for trigger in SEARCH_TRIGGERS:
        if re.search(r"(?<!\w)" + re.escape(trigger.strip()) + r"(?!\w)", text):
            return True
    if _RECENT_EVENT_PATTERN.search(text) or _RECENT_EVENT_PATTERN_REVERSED.search(text):
        return True
    return bool(previous_query and re.match(
        r"^(?:right|really|but|so|what about (?:it|that)|did it|has it|was it|"
        r"is it|they did|they have)\b", text))
