"""Resolve a conversational button reference within one short exchange."""
from dataclasses import dataclass
import re
import time

from windows_access import Control, DesktopError, Window


@dataclass(frozen=True)
class ButtonContext:
    window: Window
    title: str
    choices: tuple[Control, ...]
    click_requested: bool
    expires: float


@dataclass(frozen=True)
class ButtonRequest:
    click: bool
    name: str = ""
    previous: ButtonContext | None = None


_BUTTON = r"(?:that|this|the) button(?: (?:under (?:my |the )?(?:mouse|pointer|cursor)|i(?:'m| am) (?:pointing at|hovering over)))?"
_SEE = re.compile(rf"(?:(?:do|can) you )?(?:see|notice|spot) {_BUTTON}", re.I)
_CLICK = re.compile(
    rf"(?:(?:can|could|would|will) you )?(?:please )?(?:click|press|tap|select|hit)"
    rf"(?: on)? (it|that|this|that one|this one|{_BUTTON})(?: for me| please)?", re.I)


def parse_button_request(text, previous=None):
    """Match complete instructions only. A question alone never authorizes a click."""
    text = " ".join(text.replace("’", "'").split()).rstrip(" .?!")
    seen = _SEE.match(text)
    if seen:
        rest = text[seen.end():].lstrip(" ,.!?;:")
        if not rest:
            return ButtonRequest(False)
        text = re.sub(r"^(?:and |then )+", "", rest, flags=re.I)
        previous = None
    if _CLICK.fullmatch(text):
        return ButtonRequest(True, previous=previous)
    if previous and not seen:
        # A label by itself is a clarification only when we just offered choices.
        answer = re.fullmatch(r"(?:(click|press|tap) (?:on )?)?(?:the )?(.+?)(?: button| one)?", text, re.I)
        if answer and (answer[1] or len(previous.choices) > 1):
            name = answer[2].strip('"')
            if any(c.label.casefold() == name.casefold() for c in previous.choices):
                return ButtonRequest(bool(answer[1]) or previous.click_requested, name, previous)
    return None


def resolve_button(desktop, view, request):
    """Return the selected control, whether it was pointed at, and a clarification."""
    buttons = tuple(c for c in view.controls if c.kind == "Button" and c.runtime_id)
    prior = request.previous
    if prior:
        if time.monotonic() > prior.expires:
            raise DesktopError("That reference expired. Please point to the button again.")
        if view.window != prior.window or view.title != prior.title:
            raise DesktopError("The window changed. Please point to the button again.")
        if any(c not in buttons for c in prior.choices):
            raise DesktopError("The buttons changed. Please point to the button again.")
        buttons = prior.choices
    if request.name:
        buttons = tuple(c for c in buttons if c.label.casefold() == request.name.casefold())
    if not buttons:
        raise DesktopError("I couldn't identify a visible, enabled button in this window.")

    # A resolved two-turn reference stays bound to that control, even if the
    # pointer has since moved to the console to enter the follow-up.
    if prior and len(buttons) == 1:
        return buttons[0], False, None
    pointed = desktop.button_at_pointer(view)
    if pointed in buttons:
        return pointed, True, None
    if request.name and len(buttons) > 1:
        raise DesktopError("Several buttons have that label. Point to the one you want and ask again.")
    if len(buttons) == 1:
        return buttons[0], False, None
    return None, False, buttons
