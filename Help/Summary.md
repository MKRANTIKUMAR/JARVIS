# JARVIS on Windows

Use Python 3.11 and run these commands from the project directory in PowerShell.

```powershell
.\venv\Scripts\python.exe main.py
```

F9 selects voice, F10 selects text, and F12 stops JARVIS. A mode change cancels a pending confirmation. Operations already in progress may take time to finish.

## Voice commands

Start each new spoken command with **Hey Jarvis**. Say “Hey Jarvis, check battery” in one breath, or say “Hey Jarvis”, wait for “Yes?”, and start one command within five seconds. Afterward JARVIS waits for the wake phrase again. For a spoken confirmation, say “Hey Jarvis, yes” to approve or “no” to cancel. An unqualified “yes” cannot approve an action. In text mode, type commands and confirmations normally.

In voice mode, Whisper transcribes speech locally to check the beginning of each utterance. Ignored transcripts are discarded before command processing, logging or conversation storage. Anyone nearby who says the phrase can activate JARVIS. Press F10 to stop microphone input.

## Desktop tasks

Use the examples below in text mode, or prefix them with **Hey Jarvis** in voice mode. Keep the target app visible. In CMD, JARVIS selects the next visible non-terminal window behind the console. Check the app named in the prompt.

| Request | Behavior |
| --- | --- |
| `What's on my screen?` or `Look at my screen and explain this error` | Asks before analyzing a single window image with local Qwen3-VL. |
| `List controls` | Lists up to 25 visible controls exposed by Windows. |
| `Click Save` | Looks for one exact, visible label. |
| `Do you see that button? Click it.` | Identifies the button under the pointer or the only available labeled button. Asks which one if ambiguous and confirms before clicking. |
| `Type "Blue" into Search` | Enters one line into a matching empty field. |
| `Open Notepad and type Hello` | Opens Notepad, then asks before typing in a blank editor. |
| `Scroll down`, `Press Tab`, `Press Enter` | Sends the approved key to the selected app. Scrolling uses Page Up or Page Down. |
| `Open Edge and go to example.com` | Opens a confirmed HTTPS address. Chrome and Firefox also work. |
| `Open Chrome and search for Python tutorials and open the first result` | Sends the approved search to Google and asks before clicking a suggested visible link. |
| `Computer task, open the Preferences tab` | Uses visible control labels and local Qwen3 to propose one action at a time. |

For a button reference, keep the pointer over the intended button through confirmation. You can also ask “Hey Jarvis, do you see that button?” and follow up with “Hey Jarvis, click it.” The first question only identifies the button. If several buttons match, give a label or point to the correct one. JARVIS keeps the reference in memory for the next command for up to 30 seconds. A mode change or F8 clears it. It is never added to chat history.

Each action needs your approval. Say “Hey Jarvis, yes” or type `yes`. At a prompt, say “Hey Jarvis, instead click Back” or type `instead click Back` to replace the remaining instructions. F8 cancels a desktop task, including while waiting for the model. F12 exits JARVIS. Cancellation cannot undo completed actions or instantly interrupt a Windows call already in progress.

Tasks operate in one window at a time and stop if the window changes unexpectedly. A plan can propose up to six steps. Windows may block focus changes or expose incomplete information. For example, controls drawn inside a canvas might be invisible to Windows UI Automation. JARVIS checks for a changed view between steps, but a change does not prove the goal was achieved. Check the result, especially before approving Enter or a button that submits data.

Screenshots for analysis stay in memory. JARVIS sends the selected window image or control labels to Ollama on `127.0.0.1:11434` and excludes them from chat memory. The separate `take a screenshot` command still saves a file. Avoid analyzing sensitive windows. F10 pauses microphone input to reduce background work on battery.

### Resume a desktop task

If you press F8 or decline a step while JARVIS is asking for approval, look for the resume hint in CMD. For example, if you stopped after typing in Notepad but before clicking Save, JARVIS can continue at Save. It won't reopen Notepad or type the text again.

1. Bring the original window to the front, or place it directly behind CMD in text mode.
2. Say “Hey Jarvis, go back to what we were doing” or type `resume the task`. Ask “Where did we leave off?” for a summary alone.
3. Check the summary and confirm to let JARVIS recheck the window. Each action still needs its own approval. If the window, title or requested control has changed, check the app and give a fresh instruction. For a planned task, JARVIS uses the current controls and the steps already sent to suggest what comes next.

JARVIS holds one unfinished desktop task in memory during this session. This can include pending text, the window title, control details and the task goal. A new desktop action replaces it. Say “Hey Jarvis, forget the paused task” to discard it. Clearing history or exiting JARVIS also removes it. Saved chats, notes and examples never supply steps.

Resuming works at action prompts and during local planning once the window has been identified. If Windows may already have received input and JARVIS couldn't verify the outcome, check the app yourself and give a new instruction. Completed tasks, app launches, pointer references and file operations cannot be replayed with this command.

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

For screen explanations, install the vision model with `ollama pull qwen3-vl:2b`. Desktop planning uses local `qwen3:4b`. Named control actions work without either model.

Whisper loads `base.en` from `whisper_cache/hub` on the first non-silent recording. It can download the model if missing. Speech output uses Windows SAPI5.

## Maintenance

- `main.py` handles interaction, confirmations, and action dispatch.
- `desktop_tasks.py` handles desktop instructions and local model requests. `windows_access.py` checks the target window and operates its controls.
- `task_resume.py` recognizes resume requests and summarizes in-memory progress.
- `conversation_memory.py` stores completed chats and searches them using SQLite FTS5.
- `command_rules.py` recognizes common commands. `intent_parser.py` handles requests that need Ollama.
- `tools.py` implements file operations, Windows controls, and online lookups.
- `voice.py` handles speech recognition and playback.
- `config.py` defines paths and defaults. Optional environment variables include `JARVIS_MODEL`, `JARVIS_CITY`, and `JARVIS_REPORTS`.

Run the regression tests without using the microphone, contacting web services, or changing desktop settings.

```powershell
.\venv\Scripts\python.exe -m unittest discover -s tests -v
```
