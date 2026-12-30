# JARVIS natural language work

Phrases 1 and 2 are complete. Wait for explicit approval before starting phrase 3. Ask for permission before starting each subsequent phrase. Record the approved scope and test result here before moving to the next request.

Keep JARVIS in CMD. Support ordinary conversational variations in both voice and text, including follow-ups, without requiring a special command like “computer task”. Preserve “Hey Jarvis” in voice mode, the existing memory, confirmations, F8 task cancellation and F12 exit. A stored example is never an instruction to execute.

| Order | Requested phrase | What to check | Status |
| --- | --- | --- | --- |
| 1 | “Do you see that button? Click it.” | Resolve a reference from the current context, clarify ambiguous targets, and confirm the intended control. | Implemented and tested locally |
| 2 | “Open whichever browser I normally use.” | Resolve the user's preferred browser or the Windows default without assuming Chrome. | Implemented and tested locally |
| 3 | “Go back to what we were doing.” | Identify the previous task, summarize where it stopped and confirm before resuming. | Awaiting approval |
| 4 | “Fill this entire form for me.” | Preview field mappings, ask for missing values, skip passwords and obtain separate approval before submission. | Pending |
| 5 | “Click the second button from the left.” | Check visibility and horizontal order, clarify the row when ambiguous, and recheck the button before clicking. | Pending |
| 6 | “Watch what I'm doing and help me.” | Ask before starting observation, show when it is active, allow immediate stop, and keep screen data out of chat history. | Pending |

Also cover free-form paraphrases and multi-step requests across apps. Ask for approval before each additional example is run. Keep approvals specific to the requested phrase and test environment.

## Phrase 1 verification

The user approved implementation and a temporary-window test only. A native Windows test form with two buttons received exactly one click notification for Example B. The test supplied the foreground window, pointer coordinates and confirmation replies. The ambiguous case asked for clarification. Changing the label during approval prevented the click. The form was closed. No personal app was operated. All 85 automated tests passed, including 13 button-reference tests. Voice input was simulated.

## Phrase 2 verification

The approved launch test used the exact text command and a scripted affirmative response. JARVIS resolved the Windows default browser and opened a new visible window in the foreground. The test supplied no website address and inspected no browsing history. The 12 browser-choice tests used simulated launches and temporary memory. All 97 automated tests passed.

Desktop controls are in `desktop_tasks.py`, `windows_access.py` and `main.py`. Phrase-specific code includes `button_reference.py` and `browser_choice.py`.
