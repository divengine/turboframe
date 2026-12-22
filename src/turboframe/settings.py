# SPDX-License-Identifier: GPL-3.0-or-later
"""Typed settings in layers: the application's defaults, then each file it names, then what it sets while it
runs (#17).

The application gives the schema (a dataclass, whose fields may be dataclasses too) and the layers (stores:
``JsonStore`` or anything with ``load()`` and ``save(dict)``), lowest first. There is no global object: an
application makes its ``Settings`` and passes it where it is needed.

::

    @dataclass
    class Editor:
        tab_size: int = 4
        wrap: bool = False

    @dataclass
    class MySettings:
        theme: str = "turbo-pascal"
        editor: Editor = field(default_factory=Editor)
        keys: dict[str, str] = field(default_factory=dict)

    settings = Settings(MySettings, [Layer("user", JsonStore("myapp")),
                                     Layer("project", JsonStore(...), writable=False)], version=2,
                        migrations={1: lambda data: {**data, "theme": data.pop("palette", "turbo-pascal")}})
    settings.values.editor.tab_size     # 4, or what the user's file says, or the project's
    settings.source("editor.tab_size")  # "default", "user", "project" or "runtime"
    settings.set("editor.tab_size", 8)  # into the first writable layer (or layer="...")
    settings.override(theme="cga")      # for this run only

- **Types**: a value of the wrong type (``"four"`` for an int) is not taken; the layer below gives it, and
  ``problems`` says why. bool, int, float, str, Path, Enum, Literal, Optional, list, tuple, dict and dataclasses
  are understood.
- **Versions**: each layer's file keeps ``settings_version``. An older file is migrated in memory, by
  ``migrations[n]`` (version n to n + 1, one after another), and written in the new form at the next ``set``.
  A file of a newer version is read (the fields known) but never written.
- **Atomic**: ``JsonStore`` writes a temporary file and replaces the old one. A file shared with other
  components (histories, the colours) keeps their keys: a ``set`` reads the file again and changes only its
  field.
- **Corrupt files**: a layer's file that is not JSON, or not an object, is renamed ``<name>.corrupt`` (the
  user's settings are not lost) and read as empty; ``problems`` says so.
"""

from __future__ import annotations

import copy
import dataclasses
import enum
import json
import time
import types
import typing
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Generic, Literal, TypeVar, Union

from turboframe.i18n import _

__all__ = ["VERSION_KEY", "Layer", "Settings", "check"]

T = TypeVar("T")
VERSION_KEY = "settings_version"


@dataclass
class Layer:
    """A level of settings: ``store`` has ``load() -> dict`` and ``save(dict)``; ``writable=False`` is only
    read (a project's file in a repository, a system-wide file)."""

    name: str
    store: Any
    writable: bool = True


def check(value: Any, kind: Any) -> Any:
    """``value`` as type ``kind`` (from a JSON file: a Path from its text, an Enum from its value, a tuple from
    a list, a dataclass from an object); ValueError when it is not one."""
    origin = typing.get_origin(kind)
    args = typing.get_args(kind)
    if kind is Any:
        return value
    if origin in (Union, types.UnionType):
        for option in args:
            if option is type(None):
                if value is None:
                    return None
                continue
            try:
                return check(value, option)
            except ValueError:
                pass
        raise ValueError(_('not one of {kinds}').format(kinds=", ".join(_name(a) for a in args)))
    if origin is Literal:
        if value in args:
            return value
        raise ValueError(_('not one of {kinds}').format(kinds=", ".join(repr(a) for a in args)))
    if origin in (list, Sequence) or kind is list:
        if not isinstance(value, (list, tuple)):
            raise ValueError(_('not a list'))
        return [check(v, args[0]) for v in value] if args else list(value)
    if origin is tuple or kind is tuple:
        if not isinstance(value, (list, tuple)):
            raise ValueError(_('not a list'))
        if len(args) == 2 and args[1] is Ellipsis:
            return tuple(check(v, args[0]) for v in value)
        if args and len(args) != len(value):
            raise ValueError(_('not {count} values').format(count=len(args)))
        return tuple(check(v, a) for v, a in zip(value, args)) if args else tuple(value)
    if origin in (dict, Mapping) or kind is dict:
        if not isinstance(value, dict):
            raise ValueError(_('not an object'))
        if not args:
            return dict(value)
        return {check(k, args[0]): check(v, args[1]) for k, v in value.items()}
    if dataclasses.is_dataclass(kind):
        if isinstance(value, kind):
            return value
        if not isinstance(value, dict):
            raise ValueError(_('not an object'))
        hints = typing.get_type_hints(kind)
        known = {f.name for f in dataclasses.fields(kind)}
        return kind(**{k: check(v, hints[k]) for k, v in value.items() if k in known})
    if kind is bool:
        if isinstance(value, bool):
            return value
    elif kind is int:
        if isinstance(value, int) and not isinstance(value, bool):
            return value
    elif kind is float:
        if isinstance(value, (int, float)) and not isinstance(value, bool):
            return float(value)
    elif kind is str:
        if isinstance(value, str):
            return value
    elif isinstance(kind, type) and issubclass(kind, Path):
        if isinstance(value, (str, Path)):
            return Path(value)
    elif isinstance(kind, type) and issubclass(kind, enum.Enum):
        if isinstance(value, kind):
            return value
        try:
            return kind(value)
        except ValueError:
            pass
        raise ValueError(_('not one of {kinds}').format(kinds=", ".join(repr(m.value) for m in kind)))
    else:
        if isinstance(kind, type) and isinstance(value, kind):
            return value
    raise ValueError(_('not {kind}').format(kind=_name(kind)))


def _name(kind: Any) -> str:
    return getattr(kind, "__name__", None) or str(kind)


def _plain(value: Any) -> Any:
    """``value`` as JSON can keep it."""
    if dataclasses.is_dataclass(value) and not isinstance(value, type):
        return {f.name: _plain(getattr(value, f.name)) for f in dataclasses.fields(value)}
    if isinstance(value, enum.Enum):
        return value.value
    if isinstance(value, Path):
        return str(value)
    if isinstance(value, (list, tuple)):
        return [_plain(v) for v in value]
    if isinstance(value, dict):
        return {str(k): _plain(v) for k, v in value.items()}
    return value


class Settings(Generic[T]):
    """The settings of schema ``T`` from its defaults and ``layers`` (lowest first), and runtime overrides on
    top (see the module's description)."""

    def __init__(self, schema: type[T], layers: Sequence[Layer] = (), *, version: int = 1,
                 migrations: Mapping[int, Callable[[dict], dict]] | None = None) -> None:
        if not dataclasses.is_dataclass(schema):
            raise TypeError("a settings schema is a dataclass")
        names = [layer.name for layer in layers]
        if len(set(names)) != len(names) or {"default", "runtime"} & set(names):
            raise ValueError("layers need names of their own (not 'default' or 'runtime')")
        self.schema = schema
        self.layers = list(layers)
        self.version = version
        self.migrations = dict(migrations or {})
        self.fields = _leaves(schema)  # dotted name -> type
        self.problems: list[str] = []
        self._runtime: dict[str, Any] = {}
        self._layer_values: dict[str, dict[str, Any]] = {}
        self._newer: set[str] = set()  # layers written by a newer version: never written
        self._values: T | None = None
        self.reload()

    # ------------------------------------------------------------- reading
    def reload(self) -> T:
        """Read every layer again."""
        self.problems = []
        self._newer = set()
        self._layer_values = {layer.name: self._read(layer) for layer in self.layers}
        self._values = None
        return self.values

    @property
    def values(self) -> T:
        """The settings in force, a ``T``."""
        if self._values is None:
            self._values = self._build()
        return self._values

    def get(self, name: str) -> Any:
        """A setting by its dotted name (``"editor.tab_size"``)."""
        value: Any = self.values
        for part in name.split("."):
            value = getattr(value, part)
        return value

    def source(self, name: str) -> str:
        """Where the value in force of ``name`` comes from: "runtime", a layer's name, or "default"."""
        self._known(name)
        if name in self._runtime:
            return "runtime"
        for layer in reversed(self.layers):
            if name in self._layer_values.get(layer.name, {}):
                return layer.name
        return "default"

    def layer_value(self, name: str, layer: str) -> Any:
        """What ``layer`` says for ``name`` (KeyError: it says nothing)."""
        self._known(name)
        return self._layer_values[layer][name]

    def _read(self, layer: Layer) -> dict[str, Any]:
        data = self._load(layer)
        stored = data.pop(VERSION_KEY, None)
        if stored is None:
            stored = 1 if data else self.version
        if not isinstance(stored, int) or stored < 1:
            self.problems.append(_('{layer}: the settings version {version!r} is not understood').format(
                layer=layer.name, version=stored))
            stored = self.version
        if stored > self.version:
            self.problems.append(_('{layer}: written by a newer version ({version}); read, but not written').format(
                layer=layer.name, version=stored))
            self._newer.add(layer.name)
        while stored < self.version:
            migrate = self.migrations.get(stored)
            if migrate is not None:
                data = migrate(dict(data))
            stored += 1
        values: dict[str, Any] = {}
        for name, raw in _flatten(data, self.fields).items():
            try:
                values[name] = check(raw, self.fields[name])
            except ValueError as exc:
                self.problems.append(_('{layer}: {name} is {value!r}: {why}').format(
                    layer=layer.name, name=name, value=raw, why=exc))
        return values

    def _load(self, layer: Layer) -> dict:
        path = getattr(layer.store, "path", None)
        if not isinstance(path, Path):
            data = layer.store.load()
            return dict(data) if isinstance(data, dict) else {}
        try:
            text = path.read_text(encoding="utf-8")
        except FileNotFoundError:
            return {}
        except OSError as exc:
            self.problems.append(_('{layer}: {path} cannot be read: {why}').format(
                layer=layer.name, path=path, why=exc.strerror or exc))
            return {}
        try:
            data = json.loads(text)
            if not isinstance(data, dict):
                raise ValueError("not an object")
        except ValueError as exc:
            kept = self._set_aside(path) if layer.writable else None
            self.problems.append(
                _('{layer}: {path} is not valid settings ({why}); kept as {kept}, the layer is read as empty').format(
                    layer=layer.name, path=path, why=exc, kept=kept.name) if kept else
                _('{layer}: {path} is not valid settings ({why}); the layer is read as empty').format(
                    layer=layer.name, path=path, why=exc))
            return {}
        return data

    @staticmethod
    def _set_aside(path: Path) -> Path | None:
        target = path.with_name(path.name + ".corrupt")
        if target.exists():
            target = path.with_name(f"{path.name}.{time.strftime('%Y%m%d-%H%M%S')}.corrupt")
        try:
            path.replace(target)
        except OSError:
            return None
        return target

    def _build(self) -> T:
        merged: dict[str, Any] = {}
        for layer in self.layers:
            merged.update(self._layer_values.get(layer.name, {}))
        merged.update(self._runtime)
        return _make(self.schema, copy.deepcopy(merged), "")  # a list changed in the values changes no layer

    # ------------------------------------------------------------- writing
    def writable_layer(self, layer: str | None = None) -> Layer:
        """The layer ``set`` writes to: ``layer``, or the first writable one."""
        for candidate in self.layers:
            if (layer is None and candidate.writable) or candidate.name == layer:
                if not candidate.writable:
                    raise ValueError(f"layer {layer!r} is read-only")
                return candidate
        raise ValueError(f"no layer {layer!r}" if layer else "no writable layer")

    def set(self, name: str, value: Any, layer: str | None = None) -> None:
        """Keep ``value`` for ``name`` in ``layer`` (the first writable one by default), at once.
        ValueError: the value is not of the setting's type (nothing is written). OSError: the file could not
        be written (the value is in force all the same)."""
        self._write({name: value}, layer)

    def update(self, values: Mapping[str, Any], layer: str | None = None) -> None:
        """Several settings at once, in one write."""
        self._write(values, layer)

    def reset(self, name: str, layer: str | None = None) -> None:
        """Take ``name`` out of ``layer``: the layers below (or the default) give it again."""
        self._write({name: _REMOVE}, layer)

    def _write(self, values: Mapping[str, Any], layer_name: str | None) -> None:
        layer = self.writable_layer(layer_name)
        checked = {}
        for name, value in values.items():
            self._known(name)
            checked[name] = value if value is _REMOVE else check(_plain(value), self.fields[name])
        own = self._layer_values.setdefault(layer.name, {})
        for name, value in checked.items():
            if value is _REMOVE:
                own.pop(name, None)
            else:
                own[name] = value
        self._values = None
        if layer.name in self._newer:
            raise OSError(_('{layer} was written by a newer version: it is not written').format(layer=layer.name))
        data = self._load_raw(layer)
        for name, value in checked.items():
            _place(data, name, _REMOVE if value is _REMOVE else _plain(value))
        data[VERSION_KEY] = self.version
        layer.store.save(data)

    def _load_raw(self, layer: Layer) -> dict:
        """The layer's file as it is now (other components may share it), migrated, with every field this
        layer holds written in its own form."""
        problems = list(self.problems)
        data = self._load(layer)
        self.problems = problems  # a write reports nothing twice
        stored = data.pop(VERSION_KEY, 1 if data else self.version)
        if isinstance(stored, int):
            while stored < self.version:
                migrate = self.migrations.get(stored)
                if migrate is not None:
                    data = migrate(dict(data))
                stored += 1
        for name in self.fields:
            _place(data, name, _REMOVE)
        for name, value in self._layer_values.get(layer.name, {}).items():
            _place(data, name, _plain(value))
        return data

    # ------------------------------------------------------------- runtime
    def override(self, **values: Any) -> None:
        """Values for this run only (a command-line option, a test), above every layer. Dotted names are
        written with ``__``: ``override(editor__tab_size=2)``."""
        for key, value in values.items():
            name = key.replace("__", ".")
            self._known(name)
            self._runtime[name] = check(_plain(value), self.fields[name])
        self._values = None

    def clear_overrides(self) -> None:
        self._runtime.clear()
        self._values = None

    def _known(self, name: str) -> None:
        if name not in self.fields:
            raise KeyError(f"no setting {name!r}")


_REMOVE = object()


def _leaves(schema: type, prefix: str = "") -> dict[str, Any]:
    """Dotted name -> type, for every field that is not a dataclass itself."""
    hints = typing.get_type_hints(schema)
    leaves: dict[str, Any] = {}
    for f in dataclasses.fields(schema):
        kind = hints[f.name]
        if dataclasses.is_dataclass(kind):
            leaves.update(_leaves(kind, f"{prefix}{f.name}."))
        else:
            leaves[f"{prefix}{f.name}"] = kind
    return leaves


def _flatten(data: dict, fields: Mapping[str, Any], prefix: str = "") -> dict[str, Any]:
    flat: dict[str, Any] = {}
    for key, value in data.items():
        name = f"{prefix}{key}"
        if name in fields:
            flat[name] = value
        elif isinstance(value, dict) and any(f.startswith(name + ".") for f in fields):
            flat.update(_flatten(value, fields, name + "."))
    return flat


def _place(data: dict, name: str, value: Any) -> None:
    *parents, last = name.split(".")
    node = data
    for part in parents:
        child = node.get(part)
        if not isinstance(child, dict):
            if value is _REMOVE:
                return
            child = node[part] = {}
        node = child
    if value is _REMOVE:
        node.pop(last, None)
    else:
        node[last] = value


def _make(schema: type, values: Mapping[str, Any], prefix: str) -> Any:
    hints = typing.get_type_hints(schema)
    kwargs = {}
    for f in dataclasses.fields(schema):
        name = f"{prefix}{f.name}"
        if dataclasses.is_dataclass(hints[f.name]):
            kwargs[f.name] = _make(hints[f.name], values, name + ".")
        elif name in values:
            kwargs[f.name] = values[name]
    return schema(**kwargs)
