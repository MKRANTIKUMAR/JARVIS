"""Fill visible Windows text fields using only values supplied for this request."""
from collections import Counter
from dataclasses import dataclass
import json
import re

from windows_access import DesktopError


@dataclass(frozen=True)
class FormRequest:
    assignments: str
    submit: bool
    submit_only: bool = False


_FORM = re.compile(
    r"(?:(?:help me|i(?:['’]d like| want| need) (?:you )?to|kindly) )?"
    r"(?:fill(?: in| out)?|complete|populate|auto[ -]?fill) (?P<early>and submit )?"
    r"(?:(?:this|the|my|that) (?:entire |whole )?form(?: in| out)?|"
    r"all (?:of )?(?:the |these )?fields(?: (?:in|on) (?:this|the) form)?)"
    r"(?: for me)?(?: (?:with|using) (?P<values>.+?))?"
    r"(?:(?P<submit>,? (?:and |and then |then )submit(?: it| (?:this|the) form)?)|"
    r"(?P<keep>,? (?:without submitting|(?:but )?(?:do not|don['’]t) submit)(?: it)?))?",
    re.I,
)


def parse_form_request(text):
    text = text.strip()
    # Allow a separate submission command after fields have already been filled.
    if re.fullmatch(r"(?:please )?submit(?: the| this| current)? form(?: now)?[ .!?]*", text, re.I):
        return FormRequest("", submit=True, submit_only=True)
    match = _FORM.fullmatch(text.rstrip(" .!?"))
    if match:
        values = match["values"] or ""
        if values and match.end("values") == match.end():
            # Final punctuation may belong to a typed value, e.g. "Title=Dr."
            values = text[match.start("values"):]
        submit = bool(match["early"] or match["submit"]) and not match["keep"]
        return FormRequest(values, submit)
    return None


def _key(label):
    return label.casefold().strip(" *:")


def _labels(view):
    return Counter(_key(c.label) for c in view.controls if c.kind == "Edit")


def _assignments(text):
    result = {}
    if text:
        for pair in re.split(r"[,;]", text):
            label, sep, value = pair.partition("=")
            key = _key(label)
            if not sep or not key or not value.strip() or key in result:
                raise DesktopError("Use one Label=Value per field, separated by commas, or let me ask.")
            result[key] = value.strip()
    return result


def _submit_button(view):
    buttons = [c for c in view.controls if c.kind == "Button"
               and c.label.casefold() in ("submit", "submit form")]
    if len(buttons) != 1 or not buttons[0].runtime_id:
        raise DesktopError("I couldn't identify one Submit button. Review the form manually.")
    return buttons[0]


def _collect_entries(task, fields, supplied):
    """Treat field replies as data, never as desktop commands."""
    if supplied.keys() - {_key(c.label) for c in fields}:
        raise DesktopError("Some labels don't match a unique empty field. Check the labels and try again.")

    task.desktop.prompt_focus()
    entries = {}
    for field in fields:
        task.check()
        value = supplied.get(_key(field.label))
        if value is None:
            if task.ask_value is None:
                raise DesktopError("Please provide the missing field values.")
            value = task.ask_value(field.label)
            task.check()
            if not value or value.casefold() in ("cancel", "stop", "no", "never mind"):
                raise DesktopError("Form filling cancelled.")
            if value.casefold() in ("skip", "skip it", "skip this field", "leave it blank"):
                continue
        if not value.strip() or not value.isprintable() or len(value) > 500:
            raise DesktopError("Use a single line of up to 500 printable characters per field.")
        entries[field] = value
    return entries


def fill_form(task, window, request):
    """Approve an exact set of changes, then independently confirm any submission."""
    supplied = _assignments(request.assignments)
    if request.submit_only:
        task.approve(f"Check the visible form and Submit button in {window.app}? I'll skip passwords.")
    else:
        task.approve(f"Check visible text fields in {window.app} for empty entries? I'll skip passwords.")
    original, expected = task.desktop.observe_form()
    task.check()
    if original.window != window:
        raise DesktopError("The selected window changed. I stopped.")
    counts = _labels(original)

    def recheck():
        task.check()
        view, current = task.desktop.observe_form()
        task.check()
        if (view.window != original.window or view.title != original.title
                or current != expected or _labels(view) != counts):
            raise DesktopError("The form changed. I stopped. Check any fields already filled.")
        return view

    def submit(view, prefix=""):
        button = _submit_button(view)
        task.approve(f'{prefix}Review all values in {window.app}, "{view.title[:90]}". '
                     f'Click "{button.label}" to submit the form now?',
                     declined=f"{prefix}I left the form unsubmitted.")
        fresh = recheck()
        if _submit_button(fresh) != button:
            raise DesktopError("The Submit button changed. I didn't click.")
        task.desktop.apply(fresh, "click", button, "")
        return "I clicked Submit. Check the page for a confirmation or Submit counter."

    if request.submit_only:
        return submit(original)

    fields = [c for c, value in expected.items()
              if value == "" and _key(c.label) and counts[_key(c.label)] == 1]
    if not fields:
        return "I found no empty, uniquely labeled text fields I can safely fill."
    entries = _collect_entries(task, fields, supplied)
    if not entries:
        return "All fields skipped. I didn't change the form."

    print("\nForm preview in", window.app, json.dumps(original.title, ensure_ascii=False))
    for field, value in entries.items():
        print(" ", json.dumps(field.label, ensure_ascii=False), "->", json.dumps(value, ensure_ascii=False))
    task.approve(f"Apply the form preview shown in CMD to {window.app}? This won't click Submit.")
    for field, value in entries.items():
        view = recheck()
        task.desktop.apply(view, "type", field, value)
        expected[field] = value

    filled = recheck()
    result = f"I filled {len(entries)} {'field' if len(entries) == 1 else 'fields'}."
    if not request.submit:
        return f"{result} Review the form before submitting."
    return submit(filled, result + " ")
