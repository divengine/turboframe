# SPDX-License-Identifier: GPL-3.0-or-later
"""TurboFrame's own real-terminal tests, with the plugin an application uses (turboframe.testing.terminal).

Not collected by the unit suite (testpaths = ["tests"]): ``pytest acceptance/terminal``. Needs
``pip install -e ".[dev,terminal]"``."""

pytest_plugins = ["turboframe.testing.terminal"]
