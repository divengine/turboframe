# SPDX-License-Identifier: GPL-3.0-or-later
"""``python -m turboframe.web.pyinstaller``: prints the login hook's path, for ``--runtime-hook``."""

from turboframe.web.pyinstaller import hook_path

print(hook_path())
