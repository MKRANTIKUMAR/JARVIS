"""Session-only progress for a desktop task. Never reconstruct actions from chat."""
from dataclasses import dataclass
import re
from textwrap import shorten

from command_rules import unquote_task
from windows_access import Control, Window


_TASK = r"(?:(?:the|our|my) )?(?:(?:last|previous|paused|unfinished|earlier) )?(?:desktop )?task"
_WORK = r"what (?:we were|i was) (?:doing|working on)(?: before| earlier)?"
_PLACE = r"(?:right )?where (?:we|i|you) (?:left off|stopped|paused)"
_RESUME = re.compile(
    r"(?:(?:let's|let us|can we|could we|i'd like to|i want to|please) )*"
    rf"(?:(?:(?:go|get|take me|switch) back to|return to) (?:{_WORK}|{_TASK}|{_PLACE})"
    rf"|(?:resume|continue|carry on)(?: (?:from )?{_PLACE}| (?:with )?(?:{_WORK}|{_TASK}|it|that))?"
    rf"|pick (?:it )?up (?:from )?{_PLACE})"
)
_RECAP = re.compile(r"where did (?:we|i|you) (?:leave off|stop|pause)|what were we (?:doing|working on)")


def task_request(text, *, paused=False):
    """Recognize complete requests only, including a read-only progress question."""
    text = " ".join(unquote_task(text).lower().replace("’", "'").split()).rstrip(" .?!")
    # Leave generic conversation follow-ups to chat when no task is pending.
    if not paused and (text in ("continue", "carry on", "continue it", "continue that")
                       or _RECAP.fullmatch(text)):
        return None
    if text in ("forget the paused task", "discard the paused task", "cancel the paused task"):
        return "discard"
    if _RECAP.fullmatch(text):
        return "recap"
    if _RESUME.fullmatch(text):
        return "resume"
    return None


def _describe(step):
    action, label, value = step
    if action == "type":
        return "typing text"
    if action == "press":
        return f"pressing {value}"
    return f'clicking "{label}"'


@dataclass(frozen=True)
class TaskProgress:
    window: Window
    title: str
    remaining: tuple[str, ...] = ()
    goal: str = ""
    link_only: bool = False
    history: tuple[tuple[str, str, str], ...] = ()
    target: Control | None = None

    def summary(self):
        if self.remaining:
            step = self.remaining[0]
            if step.lower().startswith("type "):
                step = "type text"
            total = len(self.history) + len(self.remaining)
            next_step = f"Next is step {len(self.history) + 1} of {total}, {shorten(step, width=100)}."
        elif self.link_only:
            next_step = "I sent the search. Next is choosing a visible result."
        else:
            next_step = f'We were working on "{shorten(self.goal, width=100)}".'
        last = f"My last input was {_describe(self.history[-1])}. " if self.history else ""
        return f"I paused in {self.window.app}. {last}{next_step}"
