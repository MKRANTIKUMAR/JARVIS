# JARVIS on Windows

Use Python 3.11 and run these commands from the project directory in PowerShell.

```powershell
.\venv\Scripts\python.exe main.py
```

F9 selects voice, F10 selects text, and F12 stops JARVIS. A mode change cancels a pending confirmation. Operations already in progress may take time to finish.

## Voice commands

Start each new spoken command with **Hey Jarvis**. Say “Hey Jarvis, check battery” in one breath, or say “Hey Jarvis”, wait for “Yes?”, and start one command within five seconds. Afterward JARVIS waits for the wake phrase again. For a spoken confirmation, say “Hey Jarvis, yes” to approve or “no” to cancel. An unqualified “yes” cannot approve an action. In text mode, type commands and confirmations normally.

In voice mode, Whisper transcribes speech locally to check the beginning of each utterance. Ignored transcripts are discarded before command processing, logging or conversation storage. Anyone nearby who says the phrase can activate JARVIS. Press F10 to stop microphone input.

## Conversation memory

Voice and text share one local history per project folder. JARVIS saves each completed AI exchange as text. Restarting JARVIS keeps that history.

- Say “Hey Jarvis, remember that my project is called Copper Finch” to save a note even when Ollama is offline.
- Ask “Hey Jarvis, what did we discuss last time?” or “Hey Jarvis, what was my project called?” to use saved context with Ollama.
- Say “Hey Jarvis, clear conversation history” and confirm to remove all saved chats and notes. Say “no” or press F12 to cancel.

History stays in `conversations.sqlite3` beside `main.py` until cleared. Git ignores this unencrypted file and its SQLite journals. Anyone with access to the project folder can read the history. Avoid sharing a copy of the entire folder.

JARVIS sends a limited selection of recent turns, notes, and keyword matches to the configured Ollama model for chat. Older details can be missed, particularly in long messages. A specific topic or name helps retrieval. Stored messages never run as desktop commands. The history excludes raw audio, tool commands, confirmation replies, and live search results.

## Setup

For a new environment, create the virtual environment and install the direct dependencies.

```powershell
py -3.11 -m venv venv
.\venv\Scripts\python.exe -m pip install -r requirements.txt
```

Ollama runs locally and uses `qwen3:4b` by default. Install the model with `ollama pull qwen3:4b` if missing. Simple commands work without Ollama. Web searches and weather require internet access.

Whisper loads `base.en` from `whisper_cache/hub` on the first non-silent recording. It can download the model if missing. Speech output uses Windows SAPI5.

## Maintenance

- `main.py` handles interaction, confirmations, and action dispatch.
- `conversation_memory.py` stores completed chats and searches them using SQLite FTS5.
- `command_rules.py` recognizes common commands. `intent_parser.py` handles requests that need Ollama.
- `tools.py` implements file operations, Windows controls, and online lookups.
- `voice.py` handles speech recognition and playback.
- `config.py` defines paths and defaults. Optional environment variables include `JARVIS_MODEL`, `JARVIS_CITY`, and `JARVIS_REPORTS`.

Run the regression tests without using the microphone, contacting web services, or changing desktop settings.

```powershell
.\venv\Scripts\python.exe -m unittest discover -s tests -v
```
