# JARVIS

A Windows voice and text assistant with local Whisper speech recognition, Ollama chat, persistent conversation memory, and desktop controls.

## Run on Windows

Install Python 3.11 and Ollama. In PowerShell, run these commands from the project folder.

```powershell
py -3.11 -m venv venv
.\venv\Scripts\python.exe -m pip install -r requirements.txt
ollama pull qwen3:4b
ollama pull qwen3-vl:2b
.\venv\Scripts\python.exe main.py
```

## Voice and text

- **F8** stops the current desktop task and leaves JARVIS running.
- **“Hey Jarvis, go back to what we were doing.”** JARVIS summarizes the paused desktop task and asks before continuing. [See when you can resume](Help/Summary.md#resume-a-desktop-task).
- **F9** selects voice. Say “Hey Jarvis, check battery” or say “Hey Jarvis”, wait for “Yes?”, then start a command within five seconds.
- **F10** switches to typed commands. No wake phrase is needed.
- **F12** stops the assistant and cancels pending confirmations.
- To confirm a spoken action, say “Hey Jarvis, yes”. Say “no” to cancel.

Whisper checks the beginning of each spoken phrase locally. It downloads the English model on first use if needed. The wake phrase does not verify who is speaking.

## Work in a Windows app

To try the five desktop phrases, open the [offline practice form](Help/Practice-form.html) from the project folder in Chrome and follow the [Windows checklist](Help/Summary.md#check-the-five-phrases). The buttons count clicks locally. Use sample values only.

Bring an app to the front and say “Hey Jarvis, what's on my screen?” for one local image analysis. Try “Hey Jarvis, list controls” or “Hey Jarvis, click Save” for named Windows controls. For longer requests, try “Hey Jarvis, computer task, find the Preferences tab”. Check each proposed action before approving it. Reply “Hey Jarvis, instead click Cancel” to replace a step.

Try “Hey Jarvis, click the second button from the left.” If several rows match, answer with “Hey Jarvis, the bottom row” or a row number. Check the [button label and position](Help/Summary.md#choose-a-button-by-position) before approving the click.

Say “Hey Jarvis, fill this entire form for me.” Answer the prompts for visible, empty text fields and review the [form preview in CMD](Help/Summary.md#fill-a-form). JARVIS skips password fields. It only offers to click Submit if you requested submission, and asks again before clicking.

See the [desktop commands and limits](Help/Summary.md#desktop-tasks) for more examples. Screen analysis runs on demand. It does not stream your desktop.

JARVIS creates an unencrypted `conversations.sqlite3` beside `main.py`. It stays local and Git ignores it. To remove saved chats and notes, say “Hey Jarvis, clear conversation history” and confirm.

See the [command list](Help/Features.md) and [setup, memory, and test guide](Help/Summary.md).
