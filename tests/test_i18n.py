# SPDX-License-Identifier: GPL-3.0-or-later
# Adapted from divengine/divide, tests/test_i18n.py (test_language_choice, and the checks' cases),
# 44f714b131395d3528155268cfb4ebc6fb877e01; changes: turboframe.i18n's Domain and choose_language; the checks of
# turboframe.testing.i18n on catalogues made for the test; the catalogue tool on a package made for the test.
"""An application's languages: its domain, the language it chooses, its catalogues' checks and tools."""

from __future__ import annotations

import gettext
import importlib.util
import os
import sys
from pathlib import Path

import pytest

from turboframe import i18n
from turboframe.i18n import Domain, argv_language, choose_language
from turboframe.testing.i18n import (
    catalogue_problems, hotkey_problems, local_underscore_problems, marked_msgids, read_po, unique_hotkeys,
)

PO_HEAD = 'msgid ""\nmsgstr ""\n"Language: es\\n"\n"Plural-Forms: nplurals=2; plural=(n != 1);\\n"\n\n'


@pytest.fixture(autouse=True)
def english():
    yield
    i18n.use("en")


def compile_po(po: Path) -> None:
    """A .mo from a .po without Babel (CPython's msgfmt, the way gettext reads it)."""
    entries = read_po(po)
    messages = {"": "Content-Type: text/plain; charset=UTF-8\nPlural-Forms: nplurals=2; plural=(n != 1);\n"}
    for entry in entries:
        key = "\0".join(entry.ids)
        messages[key] = "\0".join(entry.strs)
    keys = sorted(messages)
    ids = b"".join(k.encode() + b"\0" for k in keys)
    strs = b"".join(messages[k].encode() + b"\0" for k in keys)
    import struct

    offsets, id_at, str_at = [], 0, 0
    for k in keys:
        offsets.append((len(k.encode()), id_at, len(messages[k].encode()), str_at))
        id_at += len(k.encode()) + 1
        str_at += len(messages[k].encode()) + 1
    start = 7 * 4 + 16 * len(keys)
    out = struct.pack("Iiiiiii", 0x950412DE, 0, len(keys), 7 * 4, 7 * 4 + 8 * len(keys), 0, 0)
    out += b"".join(struct.pack("ii", n, start + at) for n, at, _, _ in offsets)
    out += b"".join(struct.pack("ii", n, start + len(ids) + at) for _, _, n, at in offsets)
    po.with_suffix(".mo").write_bytes(out + ids + strs)


def make_app(tmp_path: Path, po_body: str) -> Path:
    src = tmp_path / "myapp"
    po = src / "locale" / "es" / "LC_MESSAGES" / "myapp.po"
    po.parent.mkdir(parents=True)
    (src / "ui.py").write_text('from myapp.i18n import _, N_, ngettext\n'
                               'TITLE = N_("~F~ile")\n'
                               'def show(n):\n'
                               '    return _("Open {name}"), ngettext("{n} file", "{n} files", n)\n', encoding="utf-8")
    po.write_text(PO_HEAD + po_body, encoding="utf-8")
    return po


GOOD = ('msgid "~F~ile"\nmsgstr "~A~rchivo"\n\nmsgid "Open {name}"\nmsgstr "Abrir {name}"\n\n'
        'msgid "{n} file"\nmsgid_plural "{n} files"\nmsgstr[0] "{n} archivo"\nmsgstr[1] "{n} archivos"\n')


# ------------------------------------------------------------------ the language
def test_language_choice(monkeypatch):
    for name in ("LANGUAGE", "LC_ALL", "LC_MESSAGES", "LANG", "MYAPP_LANGUAGE"):
        monkeypatch.delenv(name, raising=False)
    monkeypatch.setenv("LANG", "es_ES.UTF-8")
    assert i18n.system_language() == "es" and choose_language(env="MYAPP_LANGUAGE") == "es"
    monkeypatch.setenv("LANGUAGE", "fr_FR:en")
    assert i18n.system_language() == "fr"
    assert choose_language(env="MYAPP_LANGUAGE", setting="en") == "en"  # Options > Language over the system's
    assert choose_language(setting="auto") == "fr" and choose_language(setting="") == "fr"
    argv = ["/usr/bin/myapp", "--language", "de"]
    assert choose_language(program="myapp", setting="en", argv=argv) == "de"  # the command line over the setting
    monkeypatch.setenv("MYAPP_LANGUAGE", "es")
    assert choose_language(env="MYAPP_LANGUAGE", program="myapp", setting="en", argv=argv) == "es"  # over all
    assert argv_language("myapp", ["/usr/bin/myapp", "--language", "es"]) == "es"
    assert argv_language("myapp", ["myapp", "--language=en", "x"]) == "en"
    assert argv_language("myapp", ["pytest", "--language", "es"]) is None
    assert argv_language("myapp", ["myapp", "--language"]) is None


def test_an_application_domain_switches_turboframe_too(tmp_path):
    po = make_app(tmp_path, GOOD)
    compile_po(po)
    domain = Domain("myapp", po.parents[2])
    assert domain.available() == ["en", "es"] and domain.current == "en"
    assert domain.use("es_ES") == "es" and domain.current == "es"
    assert domain.gettext("Open {name}") == "Abrir {name}"
    assert domain.ngettext("{n} file", "{n} files", 2) == "{n} archivos"
    assert i18n.current == "es" and i18n._("Cancel") == "Cancelar"  # TurboFrame's texts follow
    assert domain.use("fr") == "en" and domain.gettext("Open {name}") == "Open {name}"  # no catalogue: English
    assert i18n.current == "en"
    assert domain.use("en") == "en" and i18n.current == "en"


# ------------------------------------------------------------------ the checks
def test_a_good_catalogue_has_no_problems(tmp_path):
    po = make_app(tmp_path, GOOD)
    compile_po(po)
    assert marked_msgids(po.parents[3]) == {"~F~ile", "Open {name}", "{n} file", "{n} files"}
    assert catalogue_problems(po, src=po.parents[3]) == []
    assert gettext.GNUTranslations(po.with_suffix(".mo").open("rb")).gettext("~F~ile") == "~A~rchivo"


def test_what_a_catalogue_check_finds(tmp_path):
    bad = ('msgid "~F~ile"\nmsgstr "~Ar~chivo"\n\n'  # a hotkey of two letters
           '#, fuzzy\nmsgid "Open {name}"\nmsgstr "Abrir {nombre}"\n\n'  # fuzzy (and a renamed placeholder)
           'msgid "{n} file"\nmsgid_plural "{n} files"\nmsgstr[0] "{n} archivo"\nmsgstr[1] "{x} archivos"\n\n'
           'msgid "Gone"\nmsgstr "Ido 🙂"\n')
    po = make_app(tmp_path, bad)
    problems = catalogue_problems(po, src=po.parents[3])
    assert "in the catalogue, marked nowhere: 'Gone'" in problems
    assert any(p.startswith("a hotkey is one letter") for p in problems)
    assert "untranslated (fuzzy): 'Open {name}'" in problems
    assert any(p.startswith("placeholders differ: '{n} files'") for p in problems)
    assert any(p.startswith("not one cell wide") for p in problems)
    assert "not compiled: myapp.mo" in problems
    compile_po(po)
    po.write_text(po.read_text(encoding="utf-8").replace("Ido", "Fue"), encoding="utf-8")
    assert any(p.startswith("the .mo is older") for p in catalogue_problems(po))
    (po.parents[3] / "more.py").write_text('from myapp.i18n import _\nX = _("New")\n', encoding="utf-8")
    assert "marked, not in the catalogue: 'New'" in catalogue_problems(po, src=po.parents[3])


def test_hotkeys():
    assert hotkey_problems("~F~ile", "~A~rchivo") == [] and hotkey_problems("~F2~ Save", "~F2~ Guardar") == []
    assert hotkey_problems("~F~ile", "Archivo") and hotkey_problems("~F~ile", "~Ar~chivo")
    assert unique_hotkeys(["~F~ile", "~E~dit", "~f~ind", "Help"]) == ["f"]


def test_a_local_underscore_is_found(tmp_path):
    (tmp_path / "bad.py").write_text("def f(x):\n    a, _ = x\n    return _('text')\n", encoding="utf-8")
    (tmp_path / "fine.py").write_text("def g(x):\n    return [_ for _ in x], _('text')\n", encoding="utf-8")
    assert local_underscore_problems(tmp_path) == ["bad.py:f assigns _ at [2]"]


# ------------------------------------------------------------------ the tool
@pytest.mark.skipif(importlib.util.find_spec("babel") is None, reason="Babel is not installed (the i18n extra)")
def test_the_catalogue_tool_makes_checks_and_compiles(tmp_path):
    from turboframe.i18n_tools import main

    po = make_app(tmp_path, "")
    po.unlink()
    src = str(po.parents[3])
    assert main(["--domain", "myapp", "--src", src, "extract"]) == 0
    pot = po.parents[2] / "myapp.pot"
    assert {e.ids for e in read_po(pot)} == {("~F~ile",), ("Open {name}",), ("{n} file", "{n} files")}
    assert "ORGANIZATION" not in pot.read_text(encoding="utf-8")
    assert main(["--domain", "myapp", "--src", src, "init", "es"]) == 0
    assert po.is_file() and main(["--domain", "myapp", "--src", src, "check"]) == 1  # not translated yet
    po.write_text(PO_HEAD + GOOD, encoding="utf-8")  # translated
    assert main(["--domain", "myapp", "--src", src, "all"]) == 0
    assert main(["--domain", "myapp", "--src", src, "check"]) == 0
    assert gettext.translation("myapp", po.parents[2], languages=["es"]).gettext("Open {name}") == "Abrir {name}"


def test_the_tool_runs_as_a_module(tmp_path):
    import subprocess

    done = subprocess.run([sys.executable, "-m", "turboframe.i18n_tools", "--help"], capture_output=True,
                          text=True, env={**os.environ, "PYTHONIOENCODING": "utf-8"})
    assert done.returncode == 0 and "extract" in done.stdout
