# SPDX-License-Identifier: GPL-3.0-or-later
"""Typed forms over dataclasses, a form dialog that returns one, and wizards (#14).

A form is a dataclass: each field becomes a labelled control chosen by its type, and reading the form gives
back an instance of the dataclass, or the list of what is wrong.

=====================================  ==========================================================
The field's type                       Its control
=====================================  ==========================================================
``str``                                an ``InputLine`` (``password``, ``max_len``)
``int``, ``Decimal``, ``float``        ``turboframe.ui.fields.NumberField`` (``minimum``, ``maximum``, ``step``,
                                       ``decimals``)
``datetime.date``, ``datetime.time``   ``DateField`` (the calendar on Ctrl+Down), ``TimeField`` (``seconds``)
``bool``                               a check box
an ``Enum``, a ``Literal``             radio buttons; also any field given ``choices``
``X | None``                           the same control; left empty, the field is None
=====================================  ==========================================================

``form_field()`` gives a field its label (with a ``~h~otkey``), its limits and its checks::

    @dataclass
    class Contact:
        name: str = form_field("~N~ame", required=True)
        born: date | None = form_field("~B~orn", default=None, maximum=date.today())
        kind: Kind = form_field("~K~ind", default=Kind.PERSON)

- ``Form(Contact, value)`` is the widget: ``read()`` returns a ``Contact`` or None; ``errors`` then says what
  is wrong, field by field, the summary under the fields lists it and the first wrong control gets the focus.
  A field's ``validators`` check its value; the form's ``validate`` checks the whole instance; a ValueError
  raised by the dataclass's ``__post_init__`` is shown too.
- ``FormDialog`` puts a form in a dialog with OK and Cancel; ``prompt(app, Contact, title)`` runs it and
  returns the instance, or None when cancelled (Terminal.Gui's ``Prompt<T>``).
- ``Wizard`` runs steps one after another in one dialog, with Back, Next (Finish on the last step) and Cancel:
  a step is checked before the next one opens, going back keeps what was typed, and a step can be skipped
  (``WizardStep.active``). ``FormStep`` is a step made of a form; ``run_wizard()`` returns the steps' values.
"""

from __future__ import annotations

import dataclasses
import enum
import types
import typing
from collections.abc import Callable, Iterable, Sequence
from dataclasses import MISSING
from datetime import date, time
from decimal import Decimal
from typing import Any, Generic, TypeVar

from textual.app import ComposeResult
from textual.containers import Horizontal, Vertical
from textual.widget import Widget
from textual.widgets import ContentSwitcher, Static
from textual_vision.button import Button
from textual_vision.cluster import CheckBoxes, RadioButtons
from textual_vision.constants import Command
from textual_vision.group import Group
from textual_vision.input_line import InputLine
from textual_vision.label import Label
from textual_vision.menus import parse_hotkey_text

from turboframe.i18n import _
from turboframe.ui.desktop import FRAMEWORK_COMMANDS
from turboframe.ui.dialogs import DialogScreen, TVDialog
from turboframe.ui.fields import DateField, NumberField, TimeField, TypedField

__all__ = ["CM_WIZARD_BACK", "CM_WIZARD_NEXT", "FieldSpec", "Form", "FormDialog", "FormStep", "Wizard",
           "WizardStep", "form_field", "prompt", "run_wizard"]

T = TypeVar("T")

CM_WIZARD_BACK = FRAMEWORK_COMMANDS[53]  # a wizard's Back
CM_WIZARD_NEXT = FRAMEWORK_COMMANDS[54]  # a wizard's Next

METADATA_KEY = "turboframe.form"

Validator = Callable[[Any], "str | None"]  # a value -> what is wrong with it, or None


@dataclasses.dataclass(frozen=True)
class FieldSpec:
    """What ``form_field()`` says about a field (kept in the dataclass field's metadata)."""

    label: str = ""
    required: bool = False
    validators: tuple[Validator, ...] = ()
    minimum: Any = None
    maximum: Any = None
    step: Any = None
    decimals: int | None = None
    choices: tuple[tuple[str, Any], ...] | None = None
    columns: int = 1
    password: bool = False
    max_len: int = 255
    seconds: bool = False
    width: int | None = None


def form_field(label: str = "", *, default: Any = MISSING, default_factory: Any = MISSING, required: bool = False,
               validators: Iterable[Validator] = (), minimum: Any = None, maximum: Any = None, step: Any = None,
               decimals: int | None = None, choices: Iterable[tuple[str, Any]] | None = None, columns: int = 1,
               password: bool = False, max_len: int = 255, seconds: bool = False, width: int | None = None) -> Any:
    """A dataclass field with what its form control needs.

    ``required``: a text may not be empty, an optional value may not be None (fields whose type is not
    optional need a value anyway). ``validators``: callables given the value (not None) that return what is
    wrong, or None. ``choices``: (label, value) pairs shown as radio buttons, in ``columns``.
    ``width``: the control's width in cells."""
    spec = FieldSpec(label, required, tuple(validators), minimum, maximum, step, decimals,
                     tuple(choices) if choices is not None else None, columns, password, max_len, seconds, width)
    kwargs: dict[str, Any] = {"metadata": {METADATA_KEY: spec}}
    if default is not MISSING:
        kwargs["default"] = default
    if default_factory is not MISSING:
        kwargs["default_factory"] = default_factory
    return dataclasses.field(**kwargs)


def _plain_type(annotation: Any) -> tuple[Any, bool]:
    """The type without ``None``, and whether ``None`` was allowed."""
    origin = typing.get_origin(annotation)
    if origin in (typing.Union, types.UnionType):
        args = [a for a in typing.get_args(annotation) if a is not type(None)]
        optional = len(args) < len(typing.get_args(annotation))
        if len(args) == 1:
            return args[0], optional
        raise TypeError(f"a form field has one type (and None), not {annotation!r}")
    return annotation, False


def _choice_label(value: Any) -> str:
    if isinstance(value, enum.Enum):
        if isinstance(value.value, str):
            return _(value.value) if value.value else ""
        return value.name.replace("_", " ").capitalize()
    return str(value)


class _Field:
    """One field of the form: its spec, type, control and how to read and write the control."""

    def __init__(self, field: dataclasses.Field, annotation: Any) -> None:
        self.name = field.name
        self.spec: FieldSpec = field.metadata.get(METADATA_KEY) or FieldSpec()
        self.type, self.optional = _plain_type(annotation)
        # TurboFrame's catalogue: a label of its own (the form designer's) in the language in force; an
        # application's label is not in it and stays as written
        self.label = _(self.spec.label) if self.spec.label else field.name.replace("_", " ").capitalize()
        self.choices = self._choices()
        self.control = self._make_control()

    def _choices(self) -> list[tuple[str, Any]] | None:
        if self.spec.choices is not None:
            return list(self.spec.choices)
        if isinstance(self.type, type) and issubclass(self.type, enum.Enum):
            return [(_choice_label(member), member) for member in self.type]
        if typing.get_origin(self.type) is typing.Literal:
            return [(_choice_label(value), value) for value in typing.get_args(self.type)]
        return None

    def _make_control(self) -> Widget:
        spec = self.spec
        if self.choices is not None:
            control: Widget = RadioButtons([label for label, _value in self.choices], columns=spec.columns)
        elif self.type is bool:
            control = CheckBoxes([self.label])
        elif self.type is str:
            control = InputLine(max_len=spec.max_len, password=spec.password)
        elif self.type in (int, Decimal, float):
            decimals = spec.decimals if spec.decimals is not None else (0 if self.type is int else 2)
            control = NumberField(minimum=spec.minimum, maximum=spec.maximum, decimals=decimals,
                                  step=spec.step if spec.step is not None else 1)
        elif self.type is date:
            control = DateField(minimum=spec.minimum, maximum=spec.maximum)
        elif self.type is time:
            control = TimeField(seconds=spec.seconds)
        else:
            raise TypeError(f"no form control for {self.name}: {self.type!r}")
        control.add_class("form-control")
        if spec.width is not None:
            control.styles.width = spec.width
        return control

    # ------------------------------------------------------------ values
    def write(self, value: Any) -> None:
        control = self.control
        if self.choices is not None:
            values = [v for _label, v in self.choices]
            control.value = 1 << values.index(value) if value in values else 0
            if value in values:
                control.sel = values.index(value)
        elif isinstance(control, CheckBoxes):
            control.value = 1 if value else 0
        elif isinstance(control, TypedField):
            control.value = Decimal(str(value)) if isinstance(value, float) else value
        else:
            control.data = "" if value is None else str(value)
            control._cursor_pos = len(control.data)
        control.refresh()

    def read(self) -> tuple[Any, str | None]:
        """The control's value and what is wrong with it (None when nothing is)."""
        control = self.control
        if self.choices is not None:
            chosen = control.value.bit_length() - 1
            value = self.choices[chosen][1] if chosen >= 0 else None
        elif isinstance(control, CheckBoxes):
            return bool(control.value & 1), None
        elif isinstance(control, TypedField):
            error = control.error
            if error is not None:
                return None, error
            value = control.value
            if value is not None and self.type is float:
                value = float(value)
        else:
            value = control.data
            if self.spec.required and not value.strip():
                return value, _('Required')
            if self.optional and not value:
                value = None
        if value is None or value == "":
            if value is None and (self.spec.required or not self.optional):
                return None, _('Required')
            return value, None
        for check in self.spec.validators:
            error = check(value)
            if error:
                return value, error
        return value, None

    def label_widget(self) -> Widget:
        if isinstance(self.control, CheckBoxes) and self.choices is None:
            return Static("", classes="form-label")  # a check box carries its own label
        return Label(self.label, link=self.control, classes="form-label")


class Form(Vertical, Generic[T]):
    """The controls of a dataclass's fields, each with its label, and a summary of what is wrong."""

    DEFAULT_CSS = """
    Form { height: auto; width: 1fr; }
    Form > .form-row { height: auto; width: 1fr; }
    Form .form-label { width: auto; min-width: 1; height: 1; margin-right: 1; }
    Form > .form-summary { color: $tf-verdict-error; background: $surface; text-style: bold; height: auto; width: 1fr;
                           margin-top: 1; }
    Form > .form-summary.-empty { display: none; }
    Form InputLine.-invalid .inputline--text, Form InputLine.-invalid .inputline--focused {
        color: $tf-verdict-error; text-style: bold;
    }
    """

    def __init__(self, model: type[T], value: T | None = None, *,
                 validate: Callable[[T], "str | Sequence[str] | dict[str, str] | None"] | None = None,
                 id: str | None = None, classes: str | None = None) -> None:
        super().__init__(id=id, classes=classes)
        if not dataclasses.is_dataclass(model):
            raise TypeError(f"a form is made from a dataclass, not {model!r}")
        hints = typing.get_type_hints(model, include_extras=False)
        self.model = model
        self.validate = validate
        self.fields = [_Field(f, hints[f.name]) for f in dataclasses.fields(model) if f.init]
        self.errors: dict[str, str] = {}  # field name -> what is wrong; "" for the whole form
        self.summary = Static("", classes="form-summary -empty", markup=False)
        self._label_width = max((cell_width(f.label) for f in self.fields), default=0)
        self._initial = value
        for field in self.fields:
            initial = getattr(value, field.name) if value is not None else _default(model, field.name)
            if initial is not MISSING:
                field.write(initial)

    @property
    def controls(self) -> dict[str, Widget]:
        return {f.name: f.control for f in self.fields}

    def compose(self) -> ComposeResult:
        for field in self.fields:
            with Horizontal(classes="form-row"):
                label = field.label_widget()
                label.styles.width = self._label_width
                yield label
                yield field.control
        yield self.summary

    def write(self, value: T) -> None:
        """Show ``value`` in the controls."""
        for field in self.fields:
            field.write(getattr(value, field.name))
        self._show_errors({})

    def read(self) -> T | None:
        """The instance the controls make, or None when something is wrong: ``errors`` says what, the summary
        lists it and the first wrong control gets the focus."""
        values: dict[str, Any] = {}
        errors: dict[str, str] = {}
        for field in self.fields:
            value, error = field.read()
            if error:
                errors[field.name] = error
            values[field.name] = value
        instance: T | None = None
        if not errors:
            try:
                instance = self.model(**values)
            except ValueError as exc:
                errors[""] = str(exc)
            else:
                errors = _as_errors(self.validate(instance) if self.validate is not None else None)
        self._show_errors(errors)
        return instance if not errors else None

    def _show_errors(self, errors: dict[str, str]) -> None:
        self.errors = errors
        labels = {f.name: parse_hotkey_text(f.label)[0] for f in self.fields}
        lines = [f"{labels[name]}: {error}" if name in labels else error for name, error in errors.items()]
        self.summary.update("\n".join(lines))
        self.summary.set_class(not lines, "-empty")
        for field in self.fields:
            field.control.set_class(field.name in errors, "-invalid")
        first = next((f.control for f in self.fields if f.name in errors), None)
        if first is not None:
            group = next((a for a in first.ancestors if isinstance(a, Group)), None)
            if group is not None:
                group.current = first


def cell_width(label: str) -> int:
    return len(parse_hotkey_text(label)[0])


def _default(model: type, name: str) -> Any:
    field = model.__dataclass_fields__[name]  # type: ignore[attr-defined]
    if field.default is not MISSING:
        return field.default
    if field.default_factory is not MISSING:
        return field.default_factory()
    return MISSING


def _as_errors(found: "str | Sequence[str] | dict[str, str] | None") -> dict[str, str]:
    """What a form's ``validate`` returned, as field name -> message ("" for the whole form)."""
    if not found:
        return {}
    if isinstance(found, str):
        return {"": found}
    if isinstance(found, dict):
        return {name: message for name, message in found.items() if message}
    return {"": "; ".join(found)}


class FormDialog(TVDialog, Generic[T]):
    """A form in a dialog with OK and Cancel: ``value`` holds the instance after OK. OK stays in the dialog
    while something is wrong; Enter in a control presses OK."""

    DEFAULT_CSS = """
    FormDialog > .tv-window-content { margin: 1 2 0 2; }
    """

    def __init__(self, title: str, model: type[T], value: T | None = None, *,
                 validate: Callable[[T], Any] | None = None, ok_label: str = "", width: int | None = None) -> None:
        super().__init__(title=title)
        self.form: Form[T] = Form(model, value, validate=validate)
        self.ok_label = ok_label or _('O~K~')
        self.value: T | None = None
        self._width = width

    def compose_content(self) -> ComposeResult:
        yield self.form
        with Horizontal(classes="dlg-buttons"):
            yield Button(self.ok_label, Command.OK, is_default=True, id="ok")
            yield Button(_('Cancel'), Command.CANCEL, id="cancel")

    def on_mount(self) -> None:
        self._fit()

    def _rows(self) -> int:
        rows = 0
        for field in self.form.fields:
            control = field.control
            rows += control._rows if isinstance(control, (RadioButtons, CheckBoxes)) else 1
        return rows

    def _fit(self) -> None:
        """Size the dialog to its fields, the summary's lines and the buttons."""
        widest = 0
        for field in self.form.fields:
            control = field.control
            width = control.styles.width.cells if control.styles.width and control.styles.width.cells else None
            if width is None:
                width = control.get_content_width(None, None) if isinstance(control, (RadioButtons, CheckBoxes)) \
                    else 20
            widest = max(widest, width)
        summary = len(self.form.errors)
        self.styles.width = self._width or max(40, self.form._label_width + widest + 9)
        self.styles.height = self._rows() + (summary + 1 if summary else 0) + 5

    def valid(self, command: Command) -> bool:
        if command != Command.OK:
            return True
        self.value = self.form.read()
        self._fit()
        return self.value is not None


async def prompt(app, model: type[T], title: str, value: T | None = None, *,
                 validate: Callable[[T], Any] | None = None, ok_label: str = "") -> T | None:
    """Ask for a ``model`` in a form dialog: the instance, or None when cancelled. Call from a worker."""
    dialog = FormDialog(title, model, value, validate=validate, ok_label=ok_label)
    if await app.push_screen_wait(DialogScreen(dialog)) != Command.OK:
        return None
    return dialog.value


# ------------------------------------------------------------------ wizards

class WizardStep:
    """One step of a wizard. Subclasses yield the step's widgets from ``compose()`` and may check them in
    ``check()`` (False stays on the step); ``value`` is what the step gives the wizard's result."""

    def __init__(self, title: str, *, text: str = "") -> None:
        self.title = title
        self.text = text
        self.value: Any = None

    def compose(self) -> ComposeResult:
        yield from ()

    def check(self) -> bool:
        return True

    def active(self, wizard: "Wizard") -> bool:
        """Whether the step is shown, given what the steps before it hold (``wizard.steps``)."""
        return True

    def entered(self, wizard: "Wizard") -> None:
        """The step has just been shown."""


class FormStep(WizardStep, Generic[T]):
    """A step made of a form: ``value`` is the dataclass instance once the step is passed."""

    def __init__(self, title: str, model: type[T], value: T | None = None, *, text: str = "",
                 validate: Callable[[T], Any] | None = None) -> None:
        super().__init__(title, text=text)
        self.form: Form[T] = Form(model, value, validate=validate)

    def compose(self) -> ComposeResult:
        yield self.form

    def check(self) -> bool:
        self.value = self.form.read()
        return self.value is not None


class Wizard(TVDialog):
    """Steps one after another, with Back, Next (Finish on the last step) and Cancel. The wizard ends with
    ``Command.OK`` once the last step is checked; ``values`` then holds each shown step's value."""

    DEFAULT_CSS = """
    Wizard { width: 64; height: 20; }
    Wizard .wizard-title { color: $tf-dialog-title; background: $surface; height: 1; text-style: bold; }
    Wizard .wizard-text { color: $text; background: $surface; height: auto; margin-bottom: 1; }
    Wizard ContentSwitcher { height: 1fr; width: 1fr; }
    Wizard ContentSwitcher > Vertical { height: auto; width: 1fr; }
    """

    def __init__(self, title: str, steps: Sequence[WizardStep], *, width: int | None = None,
                 height: int | None = None) -> None:
        super().__init__(title=title)
        if not steps:
            raise ValueError("a wizard has at least one step")
        self.steps = list(steps)
        self.index = 0
        self.heading = Static("", classes="wizard-title", markup=False)
        self.text = Static("", classes="wizard-text", markup=False)
        self.switcher = ContentSwitcher(initial="wizard-step-0")
        self.back_button = Button(_('< ~B~ack'), CM_WIZARD_BACK, id="back")
        self.next_button = Button(_('~N~ext >'), CM_WIZARD_NEXT, is_default=True, id="next")
        if width is not None:
            self.styles.width = width
        if height is not None:
            self.styles.height = height

    # The steps not shown stay mounted, so going back finds what was typed; Tab and the hotkeys skip them.
    def _tv_children(self) -> list[Widget]:
        return [c for c in super()._tv_children() if self._shown(c)]

    def _shown(self, widget: Widget) -> bool:
        if widget.disabled:
            return False
        node: Widget | None = widget
        while node is not None and node is not self:
            if not node.display:
                return False
            node = node.parent  # type: ignore[assignment]
        return True

    def compose_content(self) -> ComposeResult:
        yield self.heading
        yield self.text
        with self.switcher:
            for n, step in enumerate(self.steps):
                with Vertical(id=f"wizard-step-{n}"):
                    yield from step.compose()
        with Horizontal(classes="dlg-buttons"):
            yield self.back_button
            yield self.next_button
            yield Button(_('Cancel'), Command.CANCEL, id="cancel")

    def on_mount(self) -> None:
        first = self._following(-1, 1)
        self.go(first if first is not None else 0)

    @property
    def step(self) -> WizardStep:
        return self.steps[self.index]

    @property
    def values(self) -> list[Any]:
        """The value of each step shown, in order."""
        return [step.value for step in self._path()]

    def _path(self) -> list[WizardStep]:
        return [step for step in self.steps if step.active(self)]

    def _following(self, index: int, direction: int) -> int | None:
        n = index + direction
        while 0 <= n < len(self.steps):
            if self.steps[n].active(self):
                return n
            n += direction
        return None

    def go(self, index: int) -> None:
        """Show step ``index``."""
        self.index = index
        step = self.step
        path = self._path()
        number = path.index(step) + 1 if step in path else index + 1
        self.heading.update(_('Step {n} of {total}: {title}').format(n=number, total=len(path), title=step.title))
        self.text.update(step.text)
        self.text.display = bool(step.text)
        self.switcher.current = f"wizard-step-{index}"
        last = self._following(index, 1) is None
        self.next_button.text = _('~F~inish') if last else _('~N~ext >')
        self.next_button.refresh()
        self.back_button.disabled = self._following(index, -1) is None
        self.call_after_refresh(self._focus_step)
        step.entered(self)

    def _focus_step(self) -> None:
        container = self.switcher.query_one(f"#wizard-step-{self.index}")
        selectable = [c for c in self._selectable_children() if container in c.ancestors]
        self.current = selectable[0] if selectable else self.next_button

    def next(self) -> bool:
        """Check the step and go on, or finish on the last one; False when the step is not right."""
        if not self.step.check():
            return False
        following = self._following(self.index, 1)
        if following is None:
            self.end_modal(Command.OK)
        else:
            self.go(following)
        return True

    def back(self) -> bool:
        previous = self._following(self.index, -1)
        if previous is None:
            return False
        self.go(previous)
        return True

    def on_command_message(self, message) -> None:
        if message.command == CM_WIZARD_NEXT:
            message.stop()
            message.prevent_default()
            self.next()
        elif message.command == CM_WIZARD_BACK:
            message.stop()
            message.prevent_default()
            self.back()

    def valid(self, command: Command) -> bool:
        # OK comes only from the last step's Next, once that step is checked.
        return command != Command.OK or self._following(self.index, 1) is None


async def run_wizard(app, title: str, steps: Sequence[WizardStep], **kwargs: Any) -> list[Any] | None:
    """Run a wizard: the values of the steps shown, or None when cancelled. Call from a worker."""
    wizard = Wizard(title, steps, **kwargs)
    if await app.push_screen_wait(DialogScreen(wizard)) != Command.OK:
        return None
    return wizard.values
