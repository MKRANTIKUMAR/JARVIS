# JARVIS

A Windows voice and text assistant with local Whisper speech recognition, Ollama chat, persistent conversation memory, and desktop controls.

## Run on Windows

Install Python 3.11 and Ollama. In PowerShell, run these commands from the project folder.

```powershell
py -3.11 -m venv venv
.\venv\Scripts\python.exe -m pip install -r requirements.txt
ollama pull qwen3:4b
.\venv\Scripts\python.exe main.py
```

## Voice and text

- **F9** selects voice. Say “Hey Jarvis, check battery” or say “Hey Jarvis”, wait for “Yes?”, then start a command within five seconds.
- **F10** switches to typed commands. No wake phrase is needed.
- **F12** stops the assistant and cancels pending confirmations.
- To confirm a spoken action, say “Hey Jarvis, yes”. Say “no” to cancel.

Whisper checks the beginning of each spoken phrase locally. It downloads the English model on first use if needed. The wake phrase does not verify who is speaking.

JARVIS creates an unencrypted `conversations.sqlite3` beside `main.py`. It stays local and Git ignores it. To remove saved chats and notes, say “Hey Jarvis, clear conversation history” and confirm.

See the [command list](Help/Features.md) and [setup, memory, and test guide](Help/Summary.md).
