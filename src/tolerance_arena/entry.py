# SPDX-License-Identifier: EUPL-1.2
"""The ``arena`` console script: import the command line inside a guard.

The wheel of the CAD kernel links libGL, libX11 and libexpat. A minimal server or container image
has none of them, and importing ``tolerance_arena.cli`` then fails before any command can run. This
module imports nothing heavy, so it can still print the cause and the fix. Everything else is
``tolerance_arena.cli.main``.
"""

from __future__ import annotations

import importlib
import sys
from collections.abc import Callable, Sequence
from types import ModuleType

SYSTEM_LIBRARY_FIX = """\
arena: the CAD kernel could not load a system library.
  {error}
Cause: the wheel of the CAD kernel (cadquery-ocp-novtk) links libGL, libX11 and libexpat. Desktop
systems have them. Minimal server and container images often do not.
Fix, then run `arena doctor` again:
  Debian, Ubuntu: sudo apt-get install -y libgl1 libx11-6 libexpat1
  Fedora, RHEL:   sudo dnf install -y mesa-libGL libX11 expat
  As root (a container), leave out sudo.
Details: https://github.com/vladimirrott/tolerance-arena/blob/main/docs/install.md#troubleshooting"""

BROKEN_INSTALL = """\
arena: a part of the install is missing.
  {error}
Cause: the install is incomplete or damaged.
Fix: reinstall with `uv tool install --force --reinstall tolerance-arena`, or run install.sh again.
Details: https://github.com/vladimirrott/tolerance-arena/blob/main/docs/install.md#troubleshooting"""


def _import_cli() -> ModuleType:
    return importlib.import_module("tolerance_arena.cli")


def main(
    argv: Sequence[str] | None = None,
    *,
    import_cli: Callable[[], ModuleType] = _import_cli,
) -> int:
    """Run ``arena``. A failed import prints a cause and a fix and exits 2, like any failed run."""
    try:
        cli = import_cli()
    except ImportError as exc:
        text = SYSTEM_LIBRARY_FIX if "shared object" in str(exc) else BROKEN_INSTALL
        first_line = str(exc).splitlines()[0] if str(exc) else repr(exc)
        print(text.format(error=first_line), file=sys.stderr)
        return 2
    return int(cli.main(None if argv is None else list(argv)))
