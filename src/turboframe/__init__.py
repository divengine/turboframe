# SPDX-License-Identifier: GPL-3.0-or-later
"""TurboFrame: a microframework for desktop-style terminal applications.

The package holds no components yet. They are extracted one at a time, as
docs/roadmap.md describes.
"""

from __future__ import annotations

from importlib.metadata import PackageNotFoundError, version

try:
    __version__ = version("turboframe")
except PackageNotFoundError:  # running from a source tree that is not installed
    __version__ = "0+unknown"

__all__ = ["__version__"]
