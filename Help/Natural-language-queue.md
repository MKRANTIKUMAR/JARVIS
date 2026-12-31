# JARVIS natural language work

Phrases 1 through 5 are implemented. Wait for explicit approval before starting phrase 6. Ask for permission before starting each subsequent phrase. Record the approved scope and test result here before moving to the next request.

Keep JARVIS in CMD. Support ordinary conversational variations in both voice and text, including follow-ups, without requiring a special command like “computer task”. Preserve “Hey Jarvis” in voice mode, the existing memory, confirmations, F8 task cancellation and F12 exit. A stored example is never an instruction to execute.

| Order | Requested phrase | What to check | Status |
| --- | --- | --- | --- |
| 1 | “Do you see that button? Click it.” | Resolve a reference from the current context, clarify ambiguous targets, and confirm the intended control. | Implemented and tested locally |
| 2 | “Open whichever browser I normally use.” | Resolve the user's preferred browser or the Windows default without assuming Chrome. | Implemented and tested locally |
| 3 | “Go back to what we were doing.” | Identify the previous task, summarize where it stopped and confirm before resuming. | Implemented and tested in simulation |
| 4 | “Fill this entire form for me.” | Preview field mappings, ask for missing values, skip passwords and obtain separate approval before submission. | Implemented and tested in simulation |
| 5 | “Click the second button from the left.” | Check visibility and horizontal order, clarify the row when ambiguous, and recheck the button before clicking. | Implemented and tested in simulation |
| 6 | “Watch what I'm doing and help me.” | Ask before starting observation, show when it is active, allow immediate stop, and keep screen data out of chat history. | Pending |

Also cover free-form paraphrases and multi-step requests across apps. Ask for approval before each additional example is run. Keep approvals specific to the requested phrase and test environment.

## Phrase 1 verification

The user approved implementation and a temporary-window test only. A native Windows test form with two buttons received exactly one click notification for Example B. The test supplied the foreground window, pointer coordinates and confirmation replies. The ambiguous case asked for clarification. Changing the label during approval prevented the click. The form was closed. No personal app was operated. All 85 automated tests passed, including 13 button-reference tests. Voice input was simulated.

## Phrase 2 verification

The approved launch test used the exact text command and a scripted affirmative response. JARVIS resolved the Windows default browser and opened a new visible window in the foreground. The test supplied no website address and inspected no browsing history. The 12 browser-choice tests used simulated launches and temporary memory. All 97 automated tests passed.

## Phrase 3 verification

The user approved starting the next queued phrase. This change covers one paused desktop task in the current session. The simulated Notepad test stopped with F8 after typing and resumed at Save after separate resume and click approvals. The simulated browser test resumed link selection without repeating the search. Tests also covered paraphrases, changed windows and controls, voice activation, refusal, corrections, the six-step limit and F12.

All 115 tests passed, including 18 phrase 3 tests, on Linux with Python 3.12, simulated Windows imports and paths, and mocked model and voice input. No live Windows app, browser, microphone or model was used. Native Windows testing remains unverified.

## Phrase 4 verification

The user approved starting the next queued phrase. This change covers visible, uniquely labeled, empty text fields in one window. JARVIS asks for missing values, skips passwords and previews the proposed entries in CMD. Submission requires an explicit request and separate approval.

All 137 tests passed, including 22 phrase 4 tests, on Linux with Python 3.12 using simulated Windows imports, paths, UI Automation nodes and replies. Tests covered the exact voice request, typed mappings, skipped fields, changed controls and values, cancellation, and separate submission approval. No live form was filled or submitted. Native Windows testing remains unverified.

## Phrase 5 verification

The user approved starting the next queued phrase. This change covers selecting a button by position from the left or right within one visible window. Row choices expire after 30 seconds. JARVIS requires approval and rechecks the layout before clicking.

All 162 tests passed, including 25 phrase 5 tests, on Linux with Python 3.12 and simulated Windows imports, paths, UI Automation nodes, hit tests and replies. The exact voice request selected the middle of three buttons despite shuffled enumeration. Other cases covered ambiguous rows, occlusion, changed positions and identities, cancellation, corrections and a simulated app launch. No live app was opened or clicked. Native Windows testing remains unverified.

Desktop controls are in `desktop_tasks.py`, `windows_access.py` and `main.py`. Phrase-specific code includes `button_reference.py`, `browser_choice.py`, `task_resume.py`, `form_fill.py` and `button_position.py`.
