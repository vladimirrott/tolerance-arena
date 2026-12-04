# SPDX-License-Identifier: EUPL-1.2
"""What an installed copy of the tool reads at runtime, checked without a build or a network.

The wheel holds the package directory and nothing else. A runtime read of a file outside that
directory works in a checkout and fails after ``uv tool install``. These tests list every such
read, so a new one fails here before a stranger finds it.
"""

from __future__ import annotations

import ast
import importlib.util
import os
import re
import subprocess
import sys
import tomllib
from pathlib import Path

import pytest

from tolerance_arena import api, cli

ROOT = Path(__file__).resolve().parents[1]
SRC = ROOT / "src"
PACKAGE = SRC / "tolerance_arena"

# Runtime reads that leave the package. Each one needs a source checkout on purpose:
# the first finds web/dist for `arena serve`, the other two find scripts/ for the Kiro hooks.
CHECKOUT_ONLY = {
    "tolerance_arena/cli.py",
    "tolerance_arena/kiro_hooks/stop_gate.py",
    "tolerance_arena/kiro_hooks/tool_guard.py",
}


def _chain_root_is_file(node: ast.AST) -> bool:
    """True when the expression is built from ``__file__``, as in ``Path(__file__).resolve()``."""
    if isinstance(node, ast.Name):
        return node.id == "__file__"
    if isinstance(node, ast.Attribute | ast.Subscript):
        return _chain_root_is_file(node.value)
    if isinstance(node, ast.Call):
        return _chain_root_is_file(node.func) or any(_chain_root_is_file(a) for a in node.args)
    return False


def _steps_up(node: ast.AST) -> int:
    """Directories a ``__file__`` chain climbs: ``.parents[k]`` is k + 1, ``.parent`` is 1."""
    if isinstance(node, ast.Subscript) and isinstance(node.value, ast.Attribute):
        if node.value.attr == "parents" and isinstance(node.slice, ast.Constant):
            return int(node.slice.value) + 1
    if isinstance(node, ast.Attribute) and node.attr == "parent":
        return 1 + _steps_up(node.value)
    if isinstance(node, ast.Call):
        return _steps_up(node.func)
    if isinstance(node, ast.Attribute):
        return _steps_up(node.value)
    return 0


def _files_that_leave_the_package() -> set[str]:
    found: set[str] = set()
    for path in sorted(PACKAGE.rglob("*.py")):
        relative = path.relative_to(SRC)
        depth = len(relative.parts) - 1
        for node in ast.walk(ast.parse(path.read_text(encoding="utf-8"))):
            if (
                isinstance(node, ast.Subscript | ast.Attribute)
                and _chain_root_is_file(node)
                and _steps_up(node) > depth
            ):
                found.add(relative.as_posix())
    return found


def test_the_scan_sees_a_climb_out_of_the_package() -> None:
    climbing = ast.parse("Path(__file__).resolve().parents[2]").body[0]
    assert isinstance(climbing, ast.Expr)
    assert _chain_root_is_file(climbing.value)
    assert _steps_up(climbing.value) == 3
    staying = ast.parse("Path(__file__).parent / 'x.md'").body[0]
    assert isinstance(staying, ast.Expr)
    assert _steps_up(staying.value.left) == 1  # type: ignore[attr-defined]


def test_only_the_listed_modules_read_outside_the_package() -> None:
    assert _files_that_leave_the_package() == CHECKOUT_ONLY


def _resource_names() -> set[str]:
    """Every prompt file that agent code asks for, found in the source text."""
    names: set[str] = set()
    for path in sorted((PACKAGE / "agents").glob("*.py")):
        text = path.read_text(encoding="utf-8")
        names.update(re.findall(r"prompts/([a-z_]+)\.md", text))
        names.update(re.findall(r"load_prompt\(\s*\"([a-z_]+)\"\s*\)", text))
        names.update(re.findall(r"def load_prompt\(role: str = \"([a-z_]+)\"", text))
    return names


def test_every_prompt_the_code_loads_sits_inside_the_package() -> None:
    names = _resource_names()
    assert {"failure_analyst", "fixture_builder", "omission_analyst", "repair_proposer"} <= names
    spec = importlib.util.find_spec("tolerance_arena.agents")
    assert spec is not None and spec.submodule_search_locations is not None
    package_dir = Path(next(iter(spec.submodule_search_locations)))
    for name in names:
        assert (package_dir / "prompts" / f"{name}.md").is_file(), name
    assert package_dir.is_relative_to(PACKAGE)


def test_the_build_backend_ships_the_whole_package_directory() -> None:
    project = tomllib.loads((ROOT / "pyproject.toml").read_text(encoding="utf-8"))
    assert project["build-system"]["build-backend"] == "uv_build"
    backend = project.get("tool", {}).get("uv", {}).get("build-backend", {})
    # An exclude rule could drop a prompt from the wheel. A module-root other than src would
    # point the backend at a different directory.
    assert "wheel-exclude" not in backend
    assert "source-exclude" not in backend
    assert backend.get("module-root", "src") == "src"
    assert project["project"]["scripts"]["arena"] == "tolerance_arena.entry:main"


def test_the_tool_names_its_package_for_uv() -> None:
    project = tomllib.loads((ROOT / "pyproject.toml").read_text(encoding="utf-8"))
    assert project["project"]["name"] == "tolerance-arena"
    assert project["project"]["requires-python"] == ">=3.12,<3.13"


def test_serve_says_when_it_has_no_viewer_to_serve(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    captured: dict[str, object] = {}

    def fake_serve(
        *,
        host: str,
        port: int,
        run_dir: Path,
        web_dir: Path | None,
        samples_dir: Path | None,
        evidence_root: Path | None,
    ) -> int:
        captured["web_dir"] = web_dir
        return 0

    monkeypatch.setattr(api, "serve", fake_serve)
    monkeypatch.setattr(cli, "_checkout_web_dir", lambda: None)
    assert cli.main(["serve", "--port", "9001", "--run-dir", str(tmp_path)]) == 0
    err = capsys.readouterr().err
    assert captured["web_dir"] is None
    assert "serves the API only" in err
    assert "npm run build" in err
    assert "--web-dir" in err


def test_serve_stays_quiet_when_a_viewer_is_found(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    dist = tmp_path / "dist"
    dist.mkdir()
    captured: dict[str, object] = {}

    def fake_serve(
        *,
        host: str,
        port: int,
        run_dir: Path,
        web_dir: Path | None,
        samples_dir: Path | None,
        evidence_root: Path | None,
    ) -> int:
        captured["web_dir"] = web_dir
        return 0

    monkeypatch.setattr(api, "serve", fake_serve)
    monkeypatch.setattr(cli, "_checkout_web_dir", lambda: dist)
    assert cli.main(["serve", "--port", "9001", "--run-dir", str(tmp_path)]) == 0
    assert captured["web_dir"] == dist
    assert "API only" not in capsys.readouterr().err
    assert cli.main(["serve", "--port", "9001", "--web-dir", str(dist)]) == 0
    assert "API only" not in capsys.readouterr().err


def test_the_checkout_viewer_lookup_points_at_web_dist_of_the_checkout() -> None:
    found = cli._checkout_web_dir()
    assert found is None or found == ROOT / "web" / "dist"


def _isolated_env() -> dict[str, str]:
    env = {k: v for k, v in os.environ.items() if k not in {"PYTHONPATH", "VIRTUAL_ENV"}}
    env["PYTHONDONTWRITEBYTECODE"] = "1"
    return env


def test_the_spec_commands_run_from_a_directory_that_is_not_a_checkout(tmp_path: Path) -> None:
    """The fixture and spec commands need no file of the checkout and write only where told."""
    outside = tmp_path / "somewhere"
    outside.mkdir()
    assert not (outside / "pyproject.toml").exists()
    base = [sys.executable, "-I", "-m", "tolerance_arena.cli"]
    made = subprocess.run(
        [*base, "fixture", "rotating-pin", "--output", "spec"],
        cwd=outside,
        env=_isolated_env(),
        capture_output=True,
        text=True,
        timeout=300,
        check=False,
    )
    assert made.returncode == 0, made.stderr
    assert (outside / "spec" / "mechanism.yaml").is_file()
    checked = subprocess.run(
        [*base, "validate-spec", "spec/mechanism.yaml"],
        cwd=outside,
        env=_isolated_env(),
        capture_output=True,
        text=True,
        timeout=300,
        check=False,
    )
    assert checked.returncode == 0, checked.stderr
    assert sorted(p.name for p in outside.iterdir()) == ["spec"]


# --- the Containerfile, read as text; `scripts/check-install.sh` builds and runs it -------------

CONTAINERFILE = ROOT / "Containerfile"


def _instructions() -> list[tuple[str, str]]:
    """Each instruction of the Containerfile as (KEYWORD, arguments), continuation lines joined."""
    text = CONTAINERFILE.read_text(encoding="utf-8")
    joined = re.sub(r"\\\n", " ", text)
    found: list[tuple[str, str]] = []
    for line in joined.splitlines():
        stripped = line.strip()
        if stripped and not stripped.startswith("#"):
            keyword, _, rest = stripped.partition(" ")
            found.append((keyword.upper(), rest.strip()))
    return found


def test_the_containerfile_pins_its_base_image_by_tag() -> None:
    bases = [rest.split()[0] for keyword, rest in _instructions() if keyword == "FROM"]
    assert len(bases) == 2
    for base in bases:
        name, _, tag = base.rpartition(":")
        assert name and tag and tag != "latest", base
    assert len(set(bases)) == 1, "both stages use the same base, so the venv links stay valid"
    assert "python:3.12" in bases[0]
    text = CONTAINERFILE.read_text(encoding="utf-8")
    assert re.search(r"sha256:[0-9a-f]{64}", text), "the digest seen at pin time is recorded"


def test_the_containerfile_builds_from_the_lock_and_runs_the_doctor_as_a_normal_user() -> None:
    steps = _instructions()
    runs = [rest for keyword, rest in steps if keyword == "RUN"]
    assert any("uv sync --locked --no-dev" in run for run in runs)
    assert not any(re.search(r"\|\s*(ba)?sh\b", run) for run in runs), "nothing piped into a shell"
    assert ("ENTRYPOINT", '["arena"]') in steps
    assert ("CMD", '["doctor"]') in steps
    users = [rest for keyword, rest in steps if keyword == "USER"]
    assert users and users[-1] not in {"root", "0"}
    assert [keyword for keyword, _ in steps].index("USER") > [k for k, _ in steps].index("COPY")


def test_the_container_context_holds_only_what_the_build_copies() -> None:
    ignore = (ROOT / ".dockerignore").read_text(encoding="utf-8").splitlines()
    rules = [line for line in ignore if line and not line.startswith("#")]
    assert rules[0] == "*"
    allowed = {line[1:] for line in rules if line.startswith("!")}
    copied = {
        part.rstrip("/")
        for keyword, rest in _instructions()
        if keyword == "COPY" and "--from" not in rest
        for part in rest.split()[:-1]
    }
    assert copied <= {name.rstrip("/") for name in allowed}, copied - allowed
    assert not {".venv", "runs", ".git", "web"} & {name.rstrip("/") for name in allowed}
