# The UI inspector and the form designer

Status: on `main`, after v0.7.0 (#21). The other part of #21, the embedded
terminal, shipped as the console in v0.4.0 ([console.md](console.md)).

Issue #21 asked whether TurboFrame should have a UI inspector and a form
designer, as optional features with no runtime dependency, after measuring
security, portability, lifecycle and maintenance. This document gives the
answer, says what was built and where its edges are.

## 1. What was built

| Module | What it is | Example |
|---|---|---|
| `turboframe.ui.inspector` | the running application's widgets as a tree, and what each one is | `examples/designer` (Window > Inspector), or any application with `TURBOFRAME_INSPECTOR=1` |
| `turboframe.ui.designer` | a form put together field by field, tried at once, and written out as Python | `examples/designer` |

Both are made of what TurboFrame already has: Textual's widget tree,
textual-vision's flags, `ui.windows` lists, and `ui.forms`. Neither adds a
dependency or an extra.

### 1.1 The inspector

- `widget_tree(root)`: one `Node` per widget, depth first, with its depth, its
  label as a CSS selector (`Button#ok.primary`), and whether it has the focus,
  is hidden or is under the mouse.
- `widget_details(widget)`: its type and module, id, classes, region, whether
  it is shown, can take the focus or has it, is disabled, its Turbo Vision
  state and options, the styles its CSS sets (display, layout, dock, layer,
  size, colours, border) and its CSS path.
- `inspect_text(app)`: every screen of the app as indented lines, for a log,
  a bug report or a test that fails.
- `InspectorWindow`: the tree of the screen in front above (the window leaves
  itself out), the details of the widget under the bar below. The widget
  under the bar is tinted with the accent colour (the class `-tf-inspected`; an outline would cover what textual-vision widgets draw). F5 reads the tree
  again, Ctrl+F goes to the widget that had the focus before the inspector
  opened, Ctrl+C copies `inspect_text`.
- `open_inspector(app)`: the window, put on the desktop once and brought to
  the front after that.
- `DesktopApp` binds Ctrl+F12 to it only when the environment has
  `TURBOFRAME_INSPECTOR=1`. Without it nothing changes: no key, no window.

What it does not do: it does not edit styles or move widgets, it does not
record messages or frame times (Textual's `textual console` does that), and a
modal dialog hides the window while it is open (`inspect_text` still lists
the dialog's screen).

### 1.2 The form designer

A form in TurboFrame is a dataclass whose fields become controls
([`ui.forms`](../src/turboframe/ui/forms.py), #14). The designer edits a list of
`FieldDraft`: a name, a kind (text, integer, decimal, yes/no, date, time,
choice), a label with its `~h~otkey`, required, empty is None, a default and
the choices.

- `design_problems(class_name, drafts)`: names that are not Python names, are
  keywords, start with `_` or are used twice; a default the kind cannot read;
  a choice without choices; a hotkey twice, OK's `K` included.
- `build_model(class_name, drafts)`: the dataclass, made with
  `dataclasses.make_dataclass`, for the preview in the form dialog.
- `dataclass_source(class_name, drafts)`: the module an application keeps,
  with only the imports it needs and one `form_field` per field. It builds the
  same form as `build_model` (`tests/test_designer.py` checks types, defaults
  and field specs).
- `drafts_from_model(model)`: a dataclass read back into drafts, so an
  existing form can be changed. A field the designer cannot hold (an `Enum`,
  `choices` or validators given to `form_field`, a `float`) is refused with
  its name.
- `FormDesigner`: the window. Ins adds a field, Enter edits it in a form
  dialog made from `FieldDraft` (the designer is a form too), Del removes it,
  Ctrl+Up and Ctrl+Down move it, F9 tries the form, F8 shows its source in a
  `SourceWindow`, Ctrl+R renames the class.

The labels of the field dialog are TurboFrame's, so `ui.forms` now passes a
form's labels and an `Enum`'s string values through TurboFrame's catalogue: a
text that is not in it, as an application's own labels are not, is shown as
written.

## 2. The boundary

As in the [capability matrix](capability-matrix.md):

| Capability | Class | Why |
|---|---|---|
| The widget tree, regions, focus, styles | native | Textual keeps them; the inspector only reads them |
| Turbo Vision's state and options | native | textual-vision's `tv_state`, `tv_options` |
| The inspector's window, its keys and tint | composed | `ui.windows` lists and a CSS class |
| A form from a list of fields | composed | `ui.forms` already makes a form from a dataclass |
| Python source for the form | extended | a small generator in `ui.designer`; the output is ordinary `ui.forms` code |
| A layout designer (positions, sizes, columns drawn by hand) | deferred | see 3.2 |

## 3. The feasibility answers

### 3.1 Security

- **Nothing generated is executed.** The preview is a dataclass built with
  `make_dataclass` from checked names and types; the source is text written
  only where the user chooses, through the Save dialog. The designer never
  calls `exec`, `eval` or `compile` (only its test does, on the source it
  checks).
- **Names are Python identifiers**, not keywords and not private (`_x`), so a
  name cannot inject code into the source. Labels and choices go in as
  `repr()` literals.
- **The inspector only reads.** Its one write is a CSS class on the widget it
  points at, removed when the bar moves or the window closes. It is off
  unless the application opens it or the environment asks for it, so a
  hosted application ([multiuser-web.md](multiuser-web.md)) does not show its
  internals to its users by accident.

### 3.2 Portability

Both are plain Textual and textual-vision, so they run wherever TurboFrame
runs: Linux and Windows terminals, and the web modes (macOS is deferred, as
for the rest of TurboFrame: testing.md, 5). They are tested headless with
Pilot on Linux and Windows in CI. Ctrl+F12 may not reach the
application in a terminal that keeps it for itself; an application may give
the inspector a menu item (the example does: Window > Inspector).

A layout designer, where controls are placed and sized by hand, is not
built. TurboFrame's forms and dialogs size themselves from their fields
and from the text in the language in force; a layout fixed by hand breaks
when a label is translated, the terminal is small, or the text has wide
characters ([interaction-contract.md](interaction-contract.md), 1 and 4).
The tools that do draw layouts by hand keep a file of their own format
that a runtime loads: pyTermTk's designer saves a JSON file, and Terminal.Gui's
TerminalGuiDesigner writes C# code for its views. Either way, the application
then depends on the format or the generator. The designer here writes the
same dataclass a person would write, so nothing in the application depends on
it.

### 3.3 Lifecycle

The source the designer writes is the application's from then on: it is
edited by hand, kept in version control, and read back by
`drafts_from_model` while it holds only what the designer knows. There is no
second file to keep in step with the code, and no runtime piece to load it.

### 3.4 Maintenance

About 780 lines of code (the inspector 270, the designer 510) and 440 of tests, with no new dependency. The
inspector reads three things that could change in Textual (`Widget.region`,
`Widget.styles.has_rule`, `App.mouse_over`) and two in textual-vision
(`tv_state`, `tv_options`); a change there fails `tests/test_inspector.py`.
The designer follows `ui.forms`: a new control there is a new `Kind` here,
with its type, its zero, its parser and its literal.

## 4. How to use them

```bash
TURBOFRAME_INSPECTOR=1 python examples/desktop.py      # Ctrl+F12 in any application
python examples/designer/designer_desk.py              # the designer, and Window > Inspector
```

From code:

```python
from turboframe.ui.designer import FieldDraft, FormDesigner, Kind, dataclass_source
from turboframe.ui.inspector import inspect_text, open_inspector

drafts = [FieldDraft("name", Kind.TEXT, "~N~ame", required=True),
          FieldDraft("born", Kind.DATE, "~B~orn")]
print(dataclass_source("Contact", drafts))     # the module to keep
app.insert_window(FormDesigner("Contact", drafts))
open_inspector(app)                            # the widgets of the screen in front
print(inspect_text(app))                       # the same, as text
```
