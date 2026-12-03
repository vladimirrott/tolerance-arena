# SPDX-License-Identifier: EUPL-1.2
"""The ``arena`` entry point reports a missing system library instead of printing a traceback.

The wheel of the CAD kernel links libGL, libX11 and libexpat. A minimal server or container image
has none of them, and the import of ``tolerance_arena.cli`` then fails before any command runs,
so ``arena doctor`` cannot report anything. ``tolerance_arena.entry`` imports the CLI inside a
guard and turns that failure into a cause and a fix.
"""

from __future__ import annotations

import subprocess
import sys
import tomllib
from pathlib import Path
from types import SimpleNamespace

import pytest

from tolerance_arena import entry

ROOT = Path(__file__).resolve().parents[1]
LIBGL = "libGL.so.1: cannot open shared object file: No such file or directory"


def raising(error: BaseException):
    def import_cli():
        raise error

    return import_cli


def test_a_missing_system_library_gets_a_cause_and_a_fix(
    capsys: pytest.CaptureFixture[str],
) -> None:
    code = entry.main(["doctor"], import_cli=raising(ImportError(LIBGL)))
    captured = capsys.readouterr()
    assert code == 2
    assert captured.out == ""
    assert LIBGL in captured.err
    assert "libGL, libX11 and libexpat" in captured.err
    assert "sudo apt-get install -y libgl1 libx11-6 libexpat1" in captured.err
    assert "sudo dnf install -y mesa-libGL libX11 expat" in captured.err
    assert "docs/install.md" in captured.err
    assert "Traceback" not in captured.err


@pytest.mark.parametrize("library", ["libX11.so.6", "libexpat.so.1", "libstdc++.so.6"])
def test_the_message_names_whichever_library_failed(
    library: str, capsys: pytest.CaptureFixture[str]
) -> None:
    error = ImportError(f"{library}: cannot open shared object file: No such file or directory")
    assert entry.main([], import_cli=raising(error)) == 2
    assert library in capsys.readouterr().err


def test_another_import_failure_says_the_install_is_incomplete(
    capsys: pytest.CaptureFixture[str],
) -> None:
    error = ModuleNotFoundError("No module named 'build123d'")
    assert entry.main([], import_cli=raising(error)) == 2
    err = capsys.readouterr().err
    assert "No module named 'build123d'" in err
    assert "reinstall" in err
    assert "apt-get" not in err


def test_an_error_that_is_not_an_import_error_is_not_hidden() -> None:
    with pytest.raises(RuntimeError, match="boom"):
        entry.main([], import_cli=raising(RuntimeError("boom")))


def test_a_working_cli_gets_the_arguments_and_its_exit_status_comes_back() -> None:
    seen: list[object] = []

    def main(argv: object = None) -> int:
        seen.append(argv)
        return 7

    cli = SimpleNamespace(main=main)
    code = entry.main(["verify", "--angle-deg", "45"], import_cli=lambda: cli)
    assert code == 7
    assert seen == [["verify", "--angle-deg", "45"]]


def test_the_console_script_starts_at_the_guard() -> None:
    project = tomllib.loads((ROOT / "pyproject.toml").read_text(encoding="utf-8"))
    assert project["project"]["scripts"]["arena"] == "tolerance_arena.entry:main"


def test_importing_the_guard_loads_no_cad_code() -> None:
    probe = (
        "import sys, tolerance_arena.entry; "
        "sys.exit(int('build123d' in sys.modules or 'OCP' in sys.modules))"
    )
    done = subprocess.run(
        [sys.executable, "-I", "-c", probe], capture_output=True, text=True, check=False
    )
    assert done.returncode == 0, done.stderr
