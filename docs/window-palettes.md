# Window palettes

Since 0.5.0 (in development). A window can be drawn in one of six generic palettes: `blue`, `cyan`, `gray`,
`red`, `magenta` and `green`. The names are the same in every theme, and each theme draws them in its own
colours. An application asks for a palette, not for colours:

```python
from turboframe.ui.windows import TVWindow

window = TVWindow("Watches", number=3, palette="cyan")
window.palette = "red"   # at any time; only this window changes
```

`blue` is the default: the window the theme has always drawn. A window without `palette=` looks exactly as it
did before 0.5.0, and no CSS is added for it. An unknown name raises `ValueError`. A subclass sets its own
default with `PALETTE = "..."`. The debugger's list windows (`ui.debugwindows.ListWindow` and its subclasses)
use `cyan`.

Run the demo to see all six at once: `python examples/palettes.py [theme]`, or in a browser with `--web`. The
demo can switch themes (Options), move the active window (F6, Shift+F6, a click) and give the active window
another palette (Window > Palette).

## 1. Roles

Each palette has the same twelve roles (`themes.WINDOW_ROLES`). The theme exports them as CSS variables
`$tf-window-<palette>-<role>`, and `Palette.window_roles(palette)` gives them as `#RRGGBB`.

| Role | What it colours |
|---|---|
| `bg`, `text` | the window's background and its text |
| `title` | the title in the frame |
| `frame`, `frame-passive` | the frame of the active window, and of the others |
| `icon` | the frame's controls (close, zoom) |
| `list-bg`, `list-text` | a list in the window |
| `selected`, `selected-bg` | the list's current item while the list has the focus |
| `selected-passive`, `selected-passive-bg` | the same item while the focus is elsewhere |

`DesktopApp` carries the CSS (`windows.palette_css(name)`). It restyles only the window that has the palette:
its background and text, its frame (`IndicatorFrame`) and every `ListViewer` inside it. Dialogs, consoles,
editors and the other windows are not touched. A list that has colours of its own states them with
`!important` to keep them inside a palette window (the debugger's `PickList` does). The CSS uses only theme
variables, so it is the same in native and web mode.

A bare textual-vision `Application` does not get the palette CSS, because it does not have TurboFrame's
themes. Use `DesktopApp`, or add `"".join(palette_css(p) for p in WINDOW_PALETTES if p != "blue")` to your
CSS with TurboFrame's themes registered.

## 2. How each theme draws them

### 2.1 16-colour themes: turbo-pascal, turbo-c, free-pascal

These follow Turbo Vision. `blue`, `cyan` and `gray` are its three window palettes (the editor, the
debugger's and the dialog colours). `red`, `magenta` and `green` are drawn by the same rules: a bright frame
on the colour, a title that stands out (yellow, light cyan or white), and a list item shown in reverse.

| Palette | Background, text | Title | Frame (active, passive) | Focused item | Item, focus elsewhere |
|---|---|---|---|---|---|
| blue | blue, white | white (yellow in turbo-c) | white, black | the chrome's list (lightgray on green) | same |
| cyan | cyan, black | black | white, black | cyan on black | black on light cyan |
| gray | light gray, black | black | white, black | light gray on black | black on white |
| red | red, white | yellow | white, light gray | red on white | black on light red |
| magenta | magenta, white | light cyan | white, light gray | magenta on white | black on light magenta |
| green | green, black | white | white, black | green on black | black on light green |

free-pascal uses the Campbell colours. Its white is almost its light gray, so on the gray window the active
frame is blue (as Free Pascal draws a focused frame on gray), and the item away from the focus is white on
blue.

### 2.2 modern-dark

The surfaces stay near neutral. Each palette is told apart by its accent, used for the frame, the title and
the selection, and by a faint tint of that accent in the background. `cyan` is the debugger windows' panel
with their cyan frame. `gray` is a raised surface with a light frame.

### 2.3 Phosphor themes (white, green, green-black, amber, amber-black)

A phosphor theme has one hue, so the palettes differ by light, not by colour. Every value is one of the
theme's light levels, and the 16-colour mode keeps them in the hue too.

| Palette | Background | Text, title | Frame (active, passive) | Focused item |
|---|---|---|---|---|
| blue | the theme's window | as always | as always | as always |
| cyan | panel | text, max | bright, dim | bright ground, dark text |
| gray | raised | text, max | bright, dim | text-level ground |
| red | mid (the brightest ground) | max | max, text | max ground: the loudest window |
| magenta | panel | bright, max | max, dim | max ground |
| green | bg (the darkest ground) | bright, max | text, dim | text-level ground |

The limits: on a phosphor screen `cyan` and `magenta` share a background and differ in their text and frame
level, and `red` is "loud" rather than red. A phosphor theme cannot say "danger" with colour. An application
that needs that should say it in words (a title or a mark), not only with the palette.

### 2.4 With 16 colours

When the terminal has only 16 colours (`set_ansi16`, the colour depth `16`), every role snaps to the nearest
slot. The 16-colour themes keep their six palettes as they are, because they are made of slots. modern-dark's
tints and a phosphor theme's light levels do not survive: several of their palettes snap to the same black
background and the same text, and only the frame or the selection may still differ. On such a terminal,
choose turbo-pascal, turbo-c or free-pascal to tell the palettes apart.

## 3. Older or custom themes

A `Palette` created without `windows=` (an older theme, or an application's own) still has all six palettes:

- `blue` comes from its chrome, as always;
- `cyan` comes from its `debug-*` roles, so the debugger windows look as before;
- `red`, `magenta`, `green` and `gray` come from the classic 16-colour table, in the theme's own slots
  (`ansi`).

To draw them differently, give `windows={"red": {...}, ...}` with the twelve roles for each palette you
change. Any palette you leave out uses the fallback.

## 4. Matrix

These values are generated from the code (background, text, active frame, focused item). The tests check
that, for every theme, the text, the lists and the focused item have a contrast of at least 4.5:1, the title
at least 3:1, the item away from the focus at least 3:1, and the frame at least 2.2:1 (Turbo Vision's white
frame on gray is 2.3:1). They also check that the active frame differs from the passive one, and that the
six palettes differ.

| Theme | blue | cyan | gray | red | magenta | green |
|---|---|---|---|---|---|---|
| turbo-pascal | `#0000AA` `#FFFFFF` `#FFFFFF` `#AAAAAA`/`#00AA00` | `#00AAAA` `#000000` `#FFFFFF` `#00AAAA`/`#000000` | `#AAAAAA` `#000000` `#FFFFFF` `#AAAAAA`/`#000000` | `#AA0000` `#FFFFFF` `#FFFFFF` `#AA0000`/`#FFFFFF` | `#AA00AA` `#FFFFFF` `#FFFFFF` `#AA00AA`/`#FFFFFF` | `#00AA00` `#000000` `#FFFFFF` `#00AA00`/`#000000` |
| turbo-c | `#0000AA` `#FFFF55` `#FFFF55` `#AAAAAA`/`#00AA00` | `#00AAAA` `#000000` `#FFFFFF` `#00AAAA`/`#000000` | `#AAAAAA` `#000000` `#FFFFFF` `#AAAAAA`/`#000000` | `#AA0000` `#FFFFFF` `#FFFFFF` `#AA0000`/`#FFFFFF` | `#AA00AA` `#FFFFFF` `#FFFFFF` `#AA00AA`/`#FFFFFF` | `#00AA00` `#000000` `#FFFFFF` `#00AA00`/`#000000` |
| free-pascal | `#0037DA` `#F2F2F2` `#F2F2F2` `#CCCCCC`/`#13A10E` | `#3A96DD` `#0C0C0C` `#F2F2F2` `#3A96DD`/`#0C0C0C` | `#CCCCCC` `#0C0C0C` `#0037DA` `#CCCCCC`/`#0C0C0C` | `#C50F1F` `#F2F2F2` `#F2F2F2` `#C50F1F`/`#F2F2F2` | `#881798` `#F2F2F2` `#F2F2F2` `#881798`/`#F2F2F2` | `#13A10E` `#0C0C0C` `#F2F2F2` `#13A10E`/`#0C0C0C` |
| modern-dark | `#1A1D23` `#F3F5F8` `#F3F5F8` `#2B3039`/`#3D7BC4` | `#22262E` `#D8DCE3` `#5FB8C4` `#101216`/`#5FB8C4` | `#2B3039` `#D8DCE3` `#B6BCC8` `#101216`/`#B6BCC8` | `#2A1A1E` `#D8DCE3` `#FF7A85` `#F3F5F8`/`#8E2B36` | `#251C2E` `#D8DCE3` `#D9A2F2` `#F3F5F8`/`#6B3F86` | `#1B261E` `#D8DCE3` `#A8DC8C` `#101216`/`#A8DC8C` |
| phosphor-white | `#000000` `#FFFFFF` `#FFFFFF` `#141414`/`#EEEEEE` | `#141414` `#C8C8C8` `#EEEEEE` `#000000`/`#EEEEEE` | `#2A2A2A` `#C8C8C8` `#EEEEEE` `#000000`/`#C8C8C8` | `#4A4A4A` `#FFFFFF` `#FFFFFF` `#000000`/`#FFFFFF` | `#141414` `#EEEEEE` `#FFFFFF` `#000000`/`#FFFFFF` | `#000000` `#EEEEEE` `#C8C8C8` `#000000`/`#C8C8C8` |
| phosphor-green | `#06140A` `#D4FFD8` `#D4FFD8` `#0C2412`/`#8CFF96` | `#0C2412` `#4FE065` `#8CFF96` `#06140A`/`#8CFF96` | `#143A1C` `#4FE065` `#8CFF96` `#06140A`/`#4FE065` | `#1C5A26` `#D4FFD8` `#D4FFD8` `#06140A`/`#D4FFD8` | `#0C2412` `#8CFF96` `#D4FFD8` `#06140A`/`#D4FFD8` | `#06140A` `#8CFF96` `#4FE065` `#06140A`/`#4FE065` |
| phosphor-green-black | `#000000` `#D4FFD8` `#D4FFD8` `#0A1E0E`/`#8CFF96` | `#0A1E0E` `#4FE065` `#8CFF96` `#000000`/`#8CFF96` | `#123419` `#4FE065` `#8CFF96` `#000000`/`#4FE065` | `#1C5A26` `#D4FFD8` `#D4FFD8` `#000000`/`#D4FFD8` | `#0A1E0E` `#8CFF96` `#D4FFD8` `#000000`/`#D4FFD8` | `#000000` `#8CFF96` `#4FE065` `#000000`/`#4FE065` |
| phosphor-amber | `#140C02` `#FFE6B0` `#FFE6B0` `#241606`/`#FFC24D` | `#241606` `#F0A020` `#FFC24D` `#140C02`/`#FFC24D` | `#3A240A` `#F0A020` `#FFC24D` `#140C02`/`#F0A020` | `#553300` `#FFE6B0` `#FFE6B0` `#140C02`/`#FFE6B0` | `#241606` `#FFC24D` `#FFE6B0` `#140C02`/`#FFE6B0` | `#140C02` `#FFC24D` `#F0A020` `#140C02`/`#F0A020` |
| phosphor-amber-black | `#000000` `#FFE6B0` `#FFE6B0` `#1E1205`/`#FFC24D` | `#1E1205` `#F0A020` `#FFC24D` `#000000`/`#FFC24D` | `#33200A` `#F0A020` `#FFC24D` `#000000`/`#F0A020` | `#553300` `#FFE6B0` `#FFE6B0` `#000000`/`#FFE6B0` | `#1E1205` `#FFC24D` `#FFE6B0` `#000000`/`#FFE6B0` | `#000000` `#FFC24D` `#F0A020` `#000000`/`#F0A020` |
