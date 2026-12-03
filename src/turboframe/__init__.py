# SPDX-License-Identifier: GPL-3.0-or-later
"""TurboFrame: a microframework for desktop-style terminal applications, built on Textual and textual-vision.

The core, without a screen: ``process`` (the processes an application starts),
``files`` (open, save and list a project's files), ``search``, ``git``,
``lsp.session`` (a language server), ``watch`` (folders watched for changes),
``config`` and ``recent`` (settings), ``i18n`` and ``text``.

The desktop, ``turboframe.ui``: ``DesktopApp`` and the mixins an application
combines (the editor, the explorer, search, the command palette, LSP, Git,
languages and colours), their windows and dialogs.

``turboframe.testing`` drives an application in tests, headless or in a real
terminal. The guides and the API reference are in the project's wiki.
"""

from __future__ import annotations

from importlib.metadata import PackageNotFoundError, version

try:
    __version__ = version("turboframe")
except PackageNotFoundError:  # running from a source tree that is not installed
    __version__ = "0+unknown"

__all__ = ["__version__"]
