"""Resolve spoken button positions from a current, hit-tested window layout."""
from dataclasses import dataclass
import re
import time

from button_reference import parse_button_request
from windows_access import ButtonBox, DesktopError, Window


_ORDINALS = "first second third fourth fifth sixth seventh eighth ninth tenth".split()
_NUMBERS = "one two three four five six seven eight nine ten".split()
_NUMBER = rf"(?:{'|'.join(_ORDINALS + _NUMBERS)}|[1-9][0-9]?(?:st|nd|rd|th)?)"
_ROW = rf"(?:row (?:number )?{_NUMBER}|(?:top|upper|bottom|lower|middle|last|{_NUMBER})(?: row| one)?)"
_POSITION = re.compile(
    r"(?:(?:i want you to|i'd like you to|kindly) )?"
    r"(?:click|press|tap|hit|select)(?: on)? (?:the )?"
    rf"(?:(?P<ordinal>{_NUMBER})(?: button| one)?|button (?:number )?(?P<number>{_NUMBER})) "
    r"(?:(?:counting|starting) )?(?:from|on) (?:(?:the|my) )?(?P<side>left|right)(?: side)?"
    rf"(?: (?:on|in) (?:the )?(?P<row>{_ROW}))?"
)
_ANSWER = re.compile(
    rf"(?:(?:use|choose|i mean|click) )?(?:(?:the one )?(?:in|on) )?(?:the )?({_ROW})"
)


@dataclass(frozen=True)
class RowChoice:
    number: int
    side: str
    window: Window
    title: str
    rows: tuple[tuple[ButtonBox, ...], ...]
    expires: float


@dataclass(frozen=True)
class Position:
    number: int
    side: str
    row: str = ""
    previous: RowChoice | None = None


def _number(word):
    for words in (_ORDINALS, _NUMBERS):
        if word in words:
            return words.index(word) + 1
    return int(re.match(r"[0-9]+", word)[0])


def parse_position(text, previous=None):
    text = " ".join(text.casefold().replace("’", "'").split()).rstrip(" .!?")
    match = _POSITION.fullmatch(text)
    if match:
        return Position(_number(match["ordinal"] or match["number"]), match["side"], match["row"] or "")
    if isinstance(previous, RowChoice):
        answer = _ANSWER.fullmatch(text)
        if answer:
            return Position(previous.number, previous.side, answer[1], previous)
        # Users often repeat the proposed label instead of the row number.
        offset = previous.number - 1 if previous.side == "left" else -previous.number
        matches = [i for i, row in enumerate(previous.rows, 1)
                   if len(row) >= previous.number and row[offset].control.label
                   and row[offset].control.label.casefold() == text.strip('"“”')]
        if len(matches) == 1:
            return Position(previous.number, previous.side, f"row {matches[0]}", previous)
        if matches:
            return Position(previous.number, previous.side, previous=previous)
        # A vague reply cannot switch from row selection to pointer targeting.
        button = parse_button_request(text)
        if text in ("that one", "yes") or (button and button.click):
            return Position(previous.number, previous.side, previous=previous)
    return None


def button_rows(boxes):
    """Require a shared horizontal line per row and an unambiguous left-to-right order."""
    if len({box.control.runtime_id for box in boxes}) != len(boxes):
        raise DesktopError("Windows reported duplicate button identities. Try naming a button.")
    groups = []
    bottom = None
    for box in sorted(boxes, key=lambda b: b.bounds[1]):
        if bottom is None or box.bounds[1] >= bottom:
            groups.append([])
            bottom = box.bounds[3]
        groups[-1].append(box)
        bottom = max(bottom, box.bounds[3])

    rows = []
    for group in groups:
        # A tall button bridging two rows must not join them into one sequence.
        overlap = min(b.bounds[3] for b in group) - max(b.bounds[1] for b in group)
        shortest = min(b.bounds[3] - b.bounds[1] for b in group)
        row = tuple(sorted(group, key=lambda b: b.bounds[0]))
        if 2 * overlap < shortest or any(a.bounds[2] > b.bounds[0] for a, b in zip(row, row[1:])):
            raise DesktopError("The button rows overlap. Please name the button instead.")
        rows.append(row)
    return tuple(rows)


def _row_number(text, count):
    word = text.split()[0]
    if word in ("top", "upper"):
        return 1
    if word in ("bottom", "lower", "last"):
        return count
    if word == "middle":
        if count % 2 == 0:
            raise DesktopError("There isn't one middle row. Please specify a row number.")
        return count // 2 + 1
    return _number(text.split()[-1] if word == "row" else word)


def click_by_position(task, position, *, expected_view=None):
    prior = position.previous
    if prior and time.monotonic() > prior.expires:
        raise DesktopError("That row choice expired. Please ask for the button again.")
    view, boxes = task.desktop.observe_buttons()
    task.check()
    rows = button_rows(boxes)
    if ((expected_view and (view.window, view.title) != (expected_view.window, expected_view.title))
            or (prior and (view.window, view.title, rows) != (prior.window, prior.title, prior.rows))):
        raise DesktopError("The window or button layout changed. Please ask again.")

    number, side = position.number, position.side
    offset = number - 1 if side == "left" else -number
    candidates = [i for i, row in enumerate(rows, 1) if len(row) >= number]
    if position.row:
        index = _row_number(position.row, len(rows))
        if index not in candidates:
            raise DesktopError("I couldn't find that button in the requested row.")
    elif not candidates:
        raise DesktopError("No visible row has that many buttons.")
    elif len(candidates) > 1:
        task.pending_button = prior or RowChoice(number, side, view.window, view.title, rows,
                                                 time.monotonic() + 30)
        choices = [f'row {i} has "{rows[i - 1][offset].control.label[:40] or "unlabeled"}"'
                   for i in candidates[:5]]
        if len(candidates) > len(choices):
            choices.append(f"and {len(candidates) - len(choices)} more rows match")
        return "Which row do you mean? Counting from the top, " + ", ".join(choices) + "."
    else:
        index = candidates[0]

    box = rows[index - 1][offset]
    if not box.enabled or not box.control.label:
        raise DesktopError("That button is disabled or has no label. I didn't click.")
    task.approve(f'Click "{box.control.label}", button {number} from the {side} in row {index} '
                 f'of {view.window.app}, "{view.title[:90]}"?')
    fresh, boxes = task.desktop.observe_buttons()
    task.check()
    if fresh.window != view.window or fresh.title != view.title or button_rows(boxes) != rows:
        raise DesktopError("The window or button layout changed. I didn't click.")
    task.desktop.apply(fresh, "click", box.control, "", expected_button=box)
    return f'I clicked the "{box.control.label}" button.'
