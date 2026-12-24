# SPDX-License-Identifier: GPL-3.0-or-later
"""The form designer: a form put together field by field, tried at once, and written out as Python (#21).

A form in TurboFrame is a dataclass (``ui.forms``). The designer edits a list of ``FieldDraft`` (a name, a
kind, a label with its ``~h~otkey``, whether it is required or may be left empty, a default, the choices) and
turns it into the two things an application needs:

- ``build_model(class_name, drafts)``: the dataclass itself, made with ``dataclasses.make_dataclass``, for the
  preview (``prompt`` runs it in the form dialog). Nothing is executed: no source is compiled or evaluated.
- ``dataclass_source(class_name, drafts)``: the module an application keeps, with its imports and one
  ``form_field`` per field; it builds the same form.

``drafts_from_model(model)`` reads a dataclass back into drafts (the kinds the designer knows), so an existing
form can be changed. ``design_problems(class_name, drafts)`` lists what keeps a design from being a form:
names that are not Python identifiers or are used twice, a default the kind cannot read, a choice without
choices, a hotkey twice (or OK's ``K``).

``FormDesigner`` is the window: the fields in a list, Ins adds one, Enter edits the one under the bar (in a
form dialog made from ``FieldDraft``: the designer is a form too), Del removes it, Ctrl+Up and Ctrl+Down move
it, F9 tries the form, F8 shows its source, Ctrl+R renames the class.

Laying controls out by hand (positions, sizes, several columns) is not designed here: a form's layout comes
from its fields, as in the rest of TurboFrame (docs/designer.md says why).
"""

from __future__ import annotations

import dataclasses
import enum
import keyword
import typing
from dataclasses import MISSING, dataclass
from datetime import date, time
from decimal import Decimal, InvalidOperation
from typing import Any, Literal

from textual import work
from textual.app import ComposeResult
from textual.binding import Binding
from textual.containers import Vertical
from textual.widgets import Static
from textual_vision.menus import parse_hotkey_text

from turboframe.i18n import N_, _
from turboframe.ui.dialogs import information
from turboframe.ui.forms import METADATA_KEY, FieldSpec, _plain_type, form_field, prompt
from turboframe.ui.windows import HRule, MessageList, TVWindow

__all__ = ["FieldDraft", "FormDesigner", "Kind", "SourceWindow", "build_model", "dataclass_source",
           "design_problems", "drafts_from_model", "parse_default"]


class Kind(enum.Enum):
    """What a field holds; each kind is one of ``ui.forms``'s controls."""

    TEXT = N_("Text")
    INTEGER = N_("Integer")
    DECIMAL = N_("Decimal")
    YES_NO = N_("Yes/no")
    DATE = N_("Date")
    TIME = N_("Time")
    CHOICE = N_("Choice")


TYPES: dict[Kind, Any] = {Kind.TEXT: str, Kind.INTEGER: int, Kind.DECIMAL: Decimal, Kind.YES_NO: bool,
                          Kind.DATE: date, Kind.TIME: time}
ZERO: dict[Kind, Any] = {Kind.TEXT: "", Kind.INTEGER: 0, Kind.DECIMAL: Decimal("0"), Kind.YES_NO: False}
YES = ("yes", "true", "1", "on")
NO = ("no", "false", "0", "off", "")
OK_HOTKEY = "k"  # the form dialog's O~K~


def _identifier(name: str) -> str | None:
    if not name.isidentifier():
        return _("not a Python name")
    if keyword.iskeyword(name) or keyword.issoftkeyword(name):
        return _("a Python keyword")
    if name.startswith("_"):
        return _("starts with _")
    return None


def _choices(text: str) -> list[str]:
    return [part.strip() for part in text.split(",") if part.strip()]


@dataclass
class FieldDraft:
    """One field of a design; its form is the field dialog's."""

    name: str = form_field(N_("~N~ame"), default="", required=True, validators=(_identifier,))
    kind: Kind = form_field(N_("~T~ype"), default=Kind.TEXT, columns=4)
    label: str = form_field(N_("~L~abel"), default="")
    required: bool = form_field(N_("~R~equired"), default=False)
    optional: bool = form_field(N_("~E~mpty is None"), default=False)
    default: str = form_field(N_("~D~efault"), default="")
    choices: str = form_field(N_("C~h~oices"), default="")  # comma separated

    def __post_init__(self) -> None:
        parse_default(self)  # a ValueError: the field dialog shows it

    @property
    def choice_list(self) -> list[str]:
        return _choices(self.choices)

    @property
    def plain_label(self) -> str:
        return parse_hotkey_text(self.label)[0] if self.label else ""

    def line(self, name_width: int = 16, label_width: int = 20) -> str:
        """The draft as a line of the designer's list, in columns of these widths."""
        flags = [flag for flag, on in ((_("required"), self.required), (_("empty is None"), self.optional)) if on]
        default = [f"= {self.default}"] if self.default else []
        return " ".join([f"{self.name:<{name_width}}", f"{_(self.kind.value):<8}", f"{self.plain_label:<{label_width}}",
                         *default, ", ".join(flags)]).rstrip()


def parse_default(draft: FieldDraft) -> Any:
    """The draft's default as a value of its kind (MISSING when none was typed); ValueError when it cannot be
    read."""
    text = draft.default.strip()
    kind = draft.kind
    if kind is Kind.CHOICE:
        choices = draft.choice_list
        if not choices:
            raise ValueError(_("a choice needs choices, separated by commas"))
        if text and text not in choices:
            raise ValueError(_("the default is not one of the choices"))
        return text or MISSING
    if not text:
        return MISSING
    try:
        if kind is Kind.TEXT:
            return draft.default
        if kind is Kind.INTEGER:
            return int(text)
        if kind is Kind.DECIMAL:
            return Decimal(text)
        if kind is Kind.YES_NO:
            if text.lower() in YES:
                return True
            if text.lower() in NO:
                return False
            raise ValueError(text)
        if kind is Kind.DATE:
            return date.fromisoformat(text)
        return time.fromisoformat(text)
    except (ValueError, InvalidOperation):
        raise ValueError(_("the default is not a {kind}: {text}").format(kind=_(kind.value).lower(), text=text)) \
            from None


def _shape(draft: FieldDraft) -> tuple[Any, bool, Any]:
    """The field's type (without None), whether it may be None, and its default."""
    default = parse_default(draft)
    kind = draft.kind
    plain = Literal[tuple(draft.choice_list)] if kind is Kind.CHOICE else TYPES[kind]  # type: ignore[misc]
    optional = draft.optional or (default is MISSING and kind in (Kind.DATE, Kind.TIME))
    if default is MISSING:
        if optional:
            default = None
        elif kind is Kind.CHOICE:
            default = draft.choice_list[0]
        else:
            default = ZERO[kind]
    return plain, optional, default


def design_problems(class_name: str, drafts: list[FieldDraft]) -> list[str]:
    """What keeps the design from being a form, one line each; empty when it is one."""
    problems: list[str] = []
    found = _identifier(class_name) if class_name else _("no name")
    if found:
        problems.append(_("Class {name}: {problem}").format(name=class_name or "-", problem=found))
    if not drafts:
        problems.append(_("No fields"))
    names: set[str] = set()
    hotkeys: dict[str, str] = {OK_HOTKEY: "OK"}
    for draft in drafts:
        found = _identifier(draft.name)
        if found:
            problems.append(f"{draft.name or '-'}: {found}")
        elif draft.name in names:
            problems.append(_("{name}: used twice").format(name=draft.name))
        names.add(draft.name)
        try:
            parse_default(draft)
        except ValueError as error:
            problems.append(f"{draft.name}: {error}")
        hotkey = parse_hotkey_text(draft.label)[1] if draft.label else None
        if hotkey:
            if hotkey in hotkeys:
                problems.append(_("{name}: hotkey {key} is {other}'s too").format(
                    name=draft.name, key=hotkey.upper(), other=hotkeys[hotkey]))
            else:
                hotkeys[hotkey] = draft.name
    return problems


def _spec_kwargs(draft: FieldDraft) -> tuple[Any, dict[str, Any]]:
    plain, optional, default = _shape(draft)
    annotation = plain | None if optional else plain  # type: ignore[operator]
    kwargs: dict[str, Any] = {"default": default}
    if draft.required:
        kwargs["required"] = True
    return annotation, kwargs


def build_model(class_name: str, drafts: list[FieldDraft]) -> type:
    """The dataclass the design describes; ValueError with the first problem when it is not a form."""
    problems = design_problems(class_name, drafts)
    if problems:
        raise ValueError(problems[0])
    fields = []
    for draft in drafts:
        annotation, kwargs = _spec_kwargs(draft)
        fields.append((draft.name, annotation, form_field(draft.label, **kwargs)))
    return dataclasses.make_dataclass(class_name, fields)


def _literal(value: Any) -> str:
    """A default as Python source, with the names ``dataclass_source`` imports."""
    if isinstance(value, Decimal):
        return f'Decimal("{value}")'
    if isinstance(value, date):
        return f"date({value.year}, {value.month}, {value.day})"
    if isinstance(value, time):
        seconds = f", {value.second}" if value.second else ""
        return f"time({value.hour}, {value.minute}{seconds})"
    return repr(value)


def _annotation(draft: FieldDraft) -> str:
    plain, optional, _default = _shape(draft)
    if draft.kind is Kind.CHOICE:
        text = "Literal[" + ", ".join(repr(c) for c in draft.choice_list) + "]"
    else:
        text = plain.__name__
    return f"{text} | None" if optional else text


def dataclass_source(class_name: str, drafts: list[FieldDraft]) -> str:
    """The design as a Python module: its imports and the dataclass, one ``form_field`` per field."""
    problems = design_problems(class_name, drafts)
    if problems:
        raise ValueError(problems[0])
    kinds = {draft.kind for draft in drafts}
    datetime_names = [name for name, kind in (("date", Kind.DATE), ("time", Kind.TIME)) if kind in kinds]
    lines = ['"""A form made with TurboFrame\'s form designer."""', "", "from __future__ import annotations", "",
             "from dataclasses import dataclass"]
    if datetime_names:
        lines.append(f"from datetime import {', '.join(datetime_names)}")
    if Kind.DECIMAL in kinds:
        lines.append("from decimal import Decimal")
    if Kind.CHOICE in kinds:
        lines.append("from typing import Literal")
    lines += ["", "from turboframe.ui.forms import form_field", "", "", "@dataclass", f"class {class_name}:"]
    for draft in drafts:
        _plain, _optional, default = _shape(draft)
        args = [repr(draft.label)] if draft.label else []
        args.append(f"default={_literal(default)}")
        if draft.required:
            args.append("required=True")
        lines.append(f"    {draft.name}: {_annotation(draft)} = form_field({', '.join(args)})")
    return "\n".join(lines) + "\n"


def _format_default(value: Any) -> str:
    if value is MISSING or value is None:
        return ""
    if isinstance(value, bool):
        return "yes" if value else "no"
    if isinstance(value, time):
        return value.isoformat("seconds" if value.second else "minutes")
    if isinstance(value, date):
        return value.isoformat()
    return str(value)


def drafts_from_model(model: type) -> list[FieldDraft]:
    """The fields of the dataclass ``model`` as drafts; ValueError for a field the designer cannot hold (an
    Enum, ``choices`` given to ``form_field``, a validator, a type with no kind)."""
    hints = typing.get_type_hints(model)
    drafts: list[FieldDraft] = []
    for field in dataclasses.fields(model):
        spec: FieldSpec = field.metadata.get(METADATA_KEY) or FieldSpec()
        if spec.choices is not None or spec.validators:
            raise ValueError(_("{name}: choices or validators of its own, which the designer does not hold").format(
                name=field.name))
        plain, optional = _plain_type(hints[field.name])
        if typing.get_origin(plain) is Literal:
            kind, choices = Kind.CHOICE, ", ".join(str(v) for v in typing.get_args(plain))
        else:
            kind = next((k for k, t in TYPES.items() if t is plain), None)  # type: ignore[assignment]
            choices = ""
            if kind is None:
                raise ValueError(_("{name}: a type the designer does not hold: {type}").format(
                    name=field.name, type=getattr(plain, "__name__", plain)))
        default = field.default if field.default is not MISSING else MISSING
        text = _format_default(default)
        if kind in ZERO and default == ZERO[kind] and not optional:
            text = ""  # the kind's own zero: nothing typed
        if kind is Kind.CHOICE and not optional and typing.get_args(plain)[:1] == (default,):
            text = ""  # the first choice: nothing typed
        drafts.append(FieldDraft(field.name, kind, spec.label, spec.required, optional, text, choices))
    return drafts


# ------------------------------------------------------------------ the windows

class _FieldList(MessageList):
    def select_item(self, item: int) -> None:
        window = next((a for a in self.ancestors if isinstance(a, FormDesigner)), None)
        if window is not None:
            window.edit_field()


@dataclass
class _ClassName:
    name: str = form_field(N_("~C~lass name"), default="", required=True, validators=(_identifier,))


class FormDesigner(TVWindow):
    """A design's fields; the line under the list says whether it is a form yet."""

    BINDINGS = [
        Binding("insert", "add_field", show=False),
        Binding("delete", "remove_field", show=False),
        Binding("ctrl+up", "move(-1)", show=False),
        Binding("ctrl+down", "move(1)", show=False),
        Binding("f9", "preview", show=False),
        Binding("f8", "show_source", show=False),
        Binding("ctrl+r", "rename", show=False),
    ]
    DEFAULT_CSS = """
    FormDesigner .designer-fields { height: 1fr; }
    FormDesigner .designer-state { height: 2; padding: 0 1; }
    """

    def __init__(self, class_name: str = "Form", drafts: list[FieldDraft] | None = None, *, title: str = "",
                 number: int = 0) -> None:
        super().__init__(title or _("Form designer"), number=number)
        self.class_name = class_name
        self.drafts: list[FieldDraft] = list(drafts or [])
        self.fields = _FieldList([])
        self.state = Static("", classes="designer-state")

    def compose_content(self) -> ComposeResult:
        with Vertical():
            with Vertical(classes="designer-fields"):
                yield self.fields
            yield HRule()
            yield self.state

    def on_mount(self) -> None:
        self.show()

    # ------------------------------------------------------------------ the design
    def problems(self) -> list[str]:
        return design_problems(self.class_name, self.drafts)

    def model(self) -> type:
        return build_model(self.class_name, self.drafts)

    def source(self) -> str:
        return dataclass_source(self.class_name, self.drafts)

    def at_bar(self) -> int:
        return self.fields.original(self.fields.current) if self.drafts else -1

    def show(self, keep: int | None = None) -> None:
        """The list and the state line again; the bar on field ``keep`` (else where it was)."""
        keep = self.at_bar() if keep is None else keep
        name_width = max((len(draft.name) for draft in self.drafts), default=0)
        label_width = max((len(draft.plain_label) for draft in self.drafts), default=0)
        self.fields.set_list([draft.line(name_width, label_width) for draft in self.drafts]
                             or [_("(no fields: Ins adds one)")])
        if 0 <= keep < len(self.drafts):
            self.fields.focus_original(keep)
        problems = self.problems()
        head = _("{name}: {count} field(s)").format(name=self.class_name, count=len(self.drafts))
        if problems:
            more = _(" (and {n} more)").format(n=len(problems) - 1) if len(problems) > 1 else ""
            self.state.update(f"{head}\n{_('Not a form yet')}: {problems[0]}{more}")
        else:
            self.state.update(f"{head}\n{_('A form: F9 tries it, F8 shows its source')}")

    def add(self, draft: FieldDraft, at: int | None = None) -> None:
        at = len(self.drafts) if at is None else at
        self.drafts.insert(at, draft)
        self.show(at)

    def replace(self, index: int, draft: FieldDraft) -> None:
        self.drafts[index] = draft
        self.show(index)

    def remove(self, index: int) -> None:
        if 0 <= index < len(self.drafts):
            del self.drafts[index]
            self.show(min(index, len(self.drafts) - 1))

    def move(self, index: int, by: int) -> None:
        to = index + by
        if 0 <= index < len(self.drafts) and 0 <= to < len(self.drafts):
            self.drafts[index], self.drafts[to] = self.drafts[to], self.drafts[index]
            self.show(to)

    # ------------------------------------------------------------------ the keys (dialogs run in workers)
    def action_add_field(self) -> None:
        self.add_field()

    def action_remove_field(self) -> None:
        self.remove(self.at_bar())

    def action_move(self, by: int) -> None:
        self.move(self.at_bar(), by)

    def action_preview(self) -> None:
        self.preview()

    def action_show_source(self) -> None:
        self.show_source()

    def action_rename(self) -> None:
        self.rename()

    @work(group="dialog", exclusive=True)
    async def add_field(self) -> None:
        draft = await prompt(self.app, FieldDraft, _("Add a field"), FieldDraft(f"field_{len(self.drafts) + 1}"))
        if draft is not None:
            index = self.at_bar()
            self.add(draft, index + 1 if index >= 0 else None)

    @work(group="dialog", exclusive=True)
    async def edit_field(self) -> None:
        index = self.at_bar()
        if index < 0:
            return
        draft = await prompt(self.app, FieldDraft, _("Field {name}").format(name=self.drafts[index].name),
                             self.drafts[index])
        if draft is not None:
            self.replace(index, draft)

    @work(group="dialog", exclusive=True)
    async def rename(self) -> None:
        found = await prompt(self.app, _ClassName, _("The form's class"), _ClassName(self.class_name))
        if found is not None:
            self.class_name = found.name
            self.show()

    @work(group="dialog", exclusive=True)
    async def preview(self) -> None:
        problems = self.problems()
        if problems:
            await self.app.run_dialog(information(_("Not a form yet"), "\n".join(problems[:8])))
            return
        value = await prompt(self.app, self.model(), _("Try {name}").format(name=self.class_name))
        if value is not None:
            hint = getattr(self.app, "hint", None)
            if hint is not None:
                hint(repr(value))

    def show_source(self) -> SourceWindow | None:
        """The source in a window of its own (one per designer), or the problems when it is not a form yet."""
        problems = self.problems()
        if problems:
            self.app.call_later(self._tell_problems, problems)
            return None
        window = next((w for w in self.app.screen.query(SourceWindow) if w.designer is self), None)
        if window is None:
            window = SourceWindow(self)
            self.app.insert_window(window)
        else:
            window.show()
            self.app.raise_window(window)
        return window

    @work(group="dialog", exclusive=True)
    async def _tell_problems(self, problems: list[str]) -> None:
        await self.app.run_dialog(information(_("Not a form yet"), "\n".join(problems[:8])))


class SourceWindow(TVWindow):
    """A designer's source, as it is now: F5 reads it again, Ctrl+C copies it."""

    BINDINGS = [Binding("f5", "reread", show=False), Binding("ctrl+c", "copy_source", show=False)]

    def __init__(self, designer: FormDesigner) -> None:
        super().__init__(_("Source: {name}").format(name=designer.class_name))
        self.designer = designer
        self.lines = MessageList([])
        self.text = ""

    def compose_content(self) -> ComposeResult:
        yield self.lines

    def on_mount(self) -> None:
        self.show()

    def show(self) -> None:
        if self.designer.problems():
            return  # the last good source stays
        self.text = self.designer.source()
        self.lines.set_list(self.text.splitlines())

    def action_reread(self) -> None:
        self.show()

    def action_copy_source(self) -> None:
        copy = getattr(self.app, "copy_to_clipboard", None)
        if copy is not None:
            copy(self.text)
        hint = getattr(self.app, "hint", None)
        if hint is not None:
            hint(_("The source is in the clipboard"))
