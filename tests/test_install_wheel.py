# SPDX-License-Identifier: EUPL-1.2
"""The install routes with real tools: a built wheel in a clean virtualenv, uv from a git tag.

These tests build packages, create virtual environments and install from PyPI, so they need uv
and a network and take minutes. They carry the marker ``install`` and run through
``scripts/check-install.sh`` only: the three gates and the pre-push hook leave them out. A missing
``uv`` fails them, never skips them.
"""

from __future__ import annotations

import functools
import http.server
import os
import re
import shutil
import signal
import subprocess
import tarfile
import threading
import zipfile
from pathlib import Path

import pytest

pytestmark = pytest.mark.install

ROOT = Path(__file__).resolve().parents[1]
PACKAGE = ROOT / "src" / "tolerance_arena"
TIMEOUT_S = 900
SWEEP_FINDS = ["sweep", "--angles-deg", "0,30,45,60,90", "--offsets-mm=-1.2"]
SWEEP_PASSES = ["sweep", "--angles-deg", "0,30,60,90", "--offsets-mm=-1.2"]


def _uv() -> str:
    found = shutil.which("uv")
    assert found, "uv is not on PATH: these tests need it and never skip"
    return found


def _run(
    command: list[str], cwd: Path | None = None, env: dict[str, str] | None = None
) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        command,
        cwd=cwd,
        env=env,
        capture_output=True,
        text=True,
        timeout=TIMEOUT_S,
        check=False,
    )


def _clean_env(**extra: str) -> dict[str, str]:
    env = {k: v for k, v in os.environ.items() if k not in {"PYTHONPATH", "VIRTUAL_ENV"}}
    env["PYTHONDONTWRITEBYTECODE"] = "1"
    env.update(extra)
    return env


def _package_files() -> set[str]:
    return {
        f"tolerance_arena/{path.relative_to(PACKAGE).as_posix()}"
        for path in PACKAGE.rglob("*")
        if path.is_file() and "__pycache__" not in path.parts and path.suffix != ".pyc"
    }


@pytest.fixture(scope="module")
def built(tmp_path_factory: pytest.TempPathFactory) -> dict[str, Path]:
    out = tmp_path_factory.mktemp("dist")
    done = _run([_uv(), "build", "--out-dir", str(out)], cwd=ROOT)
    assert done.returncode == 0, done.stderr
    wheels = list(out.glob("*.whl"))
    sdists = list(out.glob("*.tar.gz"))
    assert len(wheels) == 1 and len(sdists) == 1, sorted(p.name for p in out.iterdir())
    return {"wheel": wheels[0], "sdist": sdists[0], "dir": out}


@pytest.fixture(scope="module")
def installed(built: dict[str, Path], tmp_path_factory: pytest.TempPathFactory) -> Path:
    """A clean virtualenv with the wheel installed from PyPI dependencies. Returns its bin dir."""
    venv = tmp_path_factory.mktemp("venv") / "env"
    made = _run([_uv(), "venv", "--python", "3.12", str(venv)])
    assert made.returncode == 0, made.stderr
    done = _run(
        [_uv(), "pip", "install", "--python", str(venv / "bin" / "python"), str(built["wheel"])]
    )
    assert done.returncode == 0, done.stderr
    return venv / "bin"


def test_the_wheel_holds_every_file_of_the_package_and_nothing_else(
    built: dict[str, Path],
) -> None:
    with zipfile.ZipFile(built["wheel"]) as wheel:
        names = {n for n in wheel.namelist() if not n.endswith("/")}
        entry_points = next(
            wheel.read(n).decode() for n in names if n.endswith("dist-info/entry_points.txt")
        )
    outside = {n for n in names if not n.startswith("tolerance_arena")}
    assert all(n.split("/")[0].endswith(".dist-info") for n in outside), sorted(outside)
    assert _package_files() <= names, sorted(_package_files() - names)
    for prompt in (
        "failure_analyst",
        "fixture_builder",
        "omission_analyst",
        "repair_proposer",
        "reviewer",
    ):
        assert f"tolerance_arena/agents/prompts/{prompt}.md" in names
    assert "arena = tolerance_arena.entry:main" in entry_points
    assert any(n.endswith("licenses/LICENSE") for n in names)


def test_the_sdist_holds_the_package_and_builds_the_wheel_without_the_checkout(
    built: dict[str, Path],
) -> None:
    with tarfile.open(built["sdist"]) as sdist:
        names = {m.name.split("/", 1)[1] for m in sdist.getmembers() if "/" in m.name}
    for needed in ("pyproject.toml", "README.md", "LICENSE"):
        assert needed in names
    assert {f"src/{n}" for n in _package_files()} <= names
    assert not any(n.startswith(("tests/", "scripts/", "docs/", ".kiro/", "web/")) for n in names)


def test_two_builds_of_one_tree_give_byte_identical_files(
    built: dict[str, Path], tmp_path: Path
) -> None:
    again = _run([_uv(), "build", "--out-dir", str(tmp_path)], cwd=ROOT)
    assert again.returncode == 0, again.stderr
    for pattern in ("*.whl", "*.tar.gz"):
        first = next(built["dir"].glob(pattern)).read_bytes()
        second = next(tmp_path.glob(pattern)).read_bytes()
        assert first == second, f"{pattern} differs between two builds"


def test_the_installed_wheel_is_the_copy_that_runs(installed: Path, tmp_path: Path) -> None:
    where = _run(
        [str(installed / "python"), "-I", "-c", "import tolerance_arena as t; print(t.__file__)"],
        cwd=tmp_path,
        env=_clean_env(),
    )
    assert where.returncode == 0, where.stderr
    assert "site-packages" in where.stdout
    assert str(ROOT) not in where.stdout


def test_doctor_and_the_offline_demo_run_from_a_directory_that_is_not_a_checkout(
    installed: Path, tmp_path: Path
) -> None:
    arena = str(installed / "arena")
    env = _clean_env()
    doctor = _run([arena, "doctor"], cwd=tmp_path, env=env)
    assert doctor.returncode == 0, doctor.stdout + doctor.stderr
    assert "doctor: ok" in doctor.stdout
    passes = _run([arena, *SWEEP_PASSES], cwd=tmp_path, env=env)
    assert passes.returncode == 0, passes.stdout + passes.stderr
    assert "campaign_conclusion: no_failure_found" in passes.stdout
    finds = _run([arena, *SWEEP_FINDS], cwd=tmp_path, env=env)
    assert finds.returncode == 1, finds.stdout + finds.stderr
    assert "campaign_conclusion: failure_found" in finds.stdout
    assert "minimum_measured_distance_mm: 0.8" in finds.stdout


def test_search_and_replay_round_trip_from_a_directory_that_is_not_a_checkout(
    installed: Path, tmp_path: Path
) -> None:
    arena = str(installed / "arena")
    env = _clean_env()
    made = _run([arena, "fixture", "rotating-pin", "--output", "spec"], cwd=tmp_path, env=env)
    assert made.returncode == 0, made.stderr
    found = _run(
        [arena, "search", "--spec", "spec/mechanism.yaml", "--budget", "12", "--seed", "42"]
        + ["--output", "bundle"],
        cwd=tmp_path,
        env=env,
    )
    assert found.returncode == 1, found.stdout + found.stderr
    assert "conclusion: failure_found" in found.stdout
    replay = _run([arena, "replay", "bundle"], cwd=tmp_path, env=env)
    assert "replay: match" in replay.stdout, replay.stdout + replay.stderr
    assert (
        "scenario-bddcb450a86a87761837efc7837bc40304a3d6944919096373918f7ba478e396" in replay.stdout
    )
    report = _run([arena, "report", "bundle"], cwd=tmp_path, env=env)
    assert report.returncode == 0, report.stderr
    assert report.stdout.strip()


def test_serve_from_the_installed_wheel_says_it_has_no_viewer(
    installed: Path, tmp_path: Path
) -> None:
    proc = subprocess.Popen(
        [str(installed / "arena"), "serve", "--port", "0", "--run-dir", str(tmp_path / "runs")],
        cwd=tmp_path,
        env=_clean_env(),
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True,
        # A background job inherits SIGINT as ignored, and Python then never raises
        # KeyboardInterrupt. Reset it so the test does not depend on how the gate was launched.
        preexec_fn=lambda: signal.signal(signal.SIGINT, signal.SIG_DFL),
    )
    try:
        assert proc.stdout is not None
        line = proc.stdout.readline()
        assert "ToleranceArena local API on http://127.0.0.1:" in line, line
    finally:
        proc.send_signal(signal.SIGINT)
        _, err = proc.communicate(timeout=60)
    assert "serves the API only" in err
    assert "npm run build" in err


def test_uv_tool_install_from_a_wheel_url_and_uninstall(
    built: dict[str, Path], tmp_path: Path
) -> None:
    """Route b: the URL of a release asset, served here from a local HTTP server."""
    handler = functools.partial(http.server.SimpleHTTPRequestHandler, directory=str(built["dir"]))
    server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), handler)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        url = f"http://127.0.0.1:{server.server_address[1]}/{built['wheel'].name}"
        env = _clean_env(
            UV_CACHE_DIR=_uv_cache(),
            UV_TOOL_DIR=str(tmp_path / "tools"),
            UV_TOOL_BIN_DIR=str(tmp_path / "bin"),
        )
        install = _run([_uv(), "tool", "install", url], cwd=tmp_path, env=env)
        assert install.returncode == 0, install.stdout + install.stderr
        doctor = _run([str(tmp_path / "bin" / "arena"), "doctor"], cwd=tmp_path, env=env)
        assert doctor.returncode == 0, doctor.stdout + doctor.stderr
        assert "doctor: ok" in doctor.stdout
        gone = _run([_uv(), "tool", "uninstall", "tolerance-arena"], cwd=tmp_path, env=env)
        assert gone.returncode == 0, gone.stderr
    finally:
        server.shutdown()
        server.server_close()
        thread.join(10)


def _snapshot(tmp: Path, tag: str) -> Path:
    """A clone of HEAD plus the working tree, committed and tagged: the routes see today's files."""
    repo = tmp / "repo"
    git = shutil.which("git")
    assert git, "git is not on PATH"
    env = {
        "HOME": str(tmp),
        "PATH": os.environ["PATH"],
        "GIT_CONFIG_GLOBAL": "/dev/null",
        "GIT_CONFIG_SYSTEM": "/dev/null",
    }

    def run_git(*args: str, cwd: Path = repo) -> str:
        done = subprocess.run(
            [git, *args], cwd=cwd, env=env, capture_output=True, text=True, check=False
        )
        assert done.returncode == 0, done.stderr
        return done.stdout

    run_git("clone", "--local", "--no-hardlinks", "-q", str(ROOT), str(repo), cwd=tmp)
    listed = run_git("ls-files", "--cached", "--others", "--exclude-standard", "-z", cwd=ROOT)
    wanted = [name for name in listed.split("\0") if name]
    for tracked in run_git("ls-files", "-z").split("\0"):
        if tracked and tracked not in wanted:
            (repo / tracked).unlink(missing_ok=True)
    for name in wanted:
        source = ROOT / name
        if source.is_file():
            (repo / name).parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(source, repo / name)
    run_git("add", "-A")
    run_git("-c", "user.name=t", "-c", "user.email=t@example.invalid", "commit", "-q", "-m", "snap")
    run_git("tag", tag)
    return repo


@pytest.fixture(scope="module")
def tagged_clone(tmp_path_factory: pytest.TempPathFactory) -> tuple[Path, str]:
    tag = "v0.0.0-install-test"
    return _snapshot(tmp_path_factory.mktemp("snap"), tag), tag


def _uv_cache() -> str:
    done = _run([_uv(), "cache", "dir"])
    assert done.returncode == 0, done.stderr
    return done.stdout.strip()


def test_uvx_runs_the_doctor_from_a_git_tag(tagged_clone: tuple[Path, str], tmp_path: Path) -> None:
    repo, tag = tagged_clone
    done = _run(
        [_uv(), "tool", "run", "--from", f"git+file://{repo}@{tag}", "arena", "doctor"],
        cwd=tmp_path,
        env=_clean_env(UV_CACHE_DIR=_uv_cache()),
    )
    assert done.returncode == 0, done.stdout + done.stderr
    assert "doctor: ok" in done.stdout


def test_uv_tool_install_from_a_git_tag_and_uninstall(
    tagged_clone: tuple[Path, str], tmp_path: Path
) -> None:
    repo, tag = tagged_clone
    env = _clean_env(
        UV_CACHE_DIR=_uv_cache(),
        UV_TOOL_DIR=str(tmp_path / "tools"),
        UV_TOOL_BIN_DIR=str(tmp_path / "bin"),
    )
    install = _run([_uv(), "tool", "install", f"git+file://{repo}@{tag}"], cwd=tmp_path, env=env)
    assert install.returncode == 0, install.stdout + install.stderr
    arena = tmp_path / "bin" / "arena"
    doctor = _run([str(arena), "doctor"], cwd=tmp_path, env=env)
    assert doctor.returncode == 0, doctor.stdout + doctor.stderr
    gone = _run([_uv(), "tool", "uninstall", "tolerance-arena"], cwd=tmp_path, env=env)
    assert gone.returncode == 0, gone.stderr
    assert not arena.exists()


def test_install_sh_installs_checks_and_removes_with_real_uv(
    tagged_clone: tuple[Path, str], tmp_path: Path
) -> None:
    repo, tag = tagged_clone
    env = _clean_env(
        UV_CACHE_DIR=_uv_cache(),
        UV_TOOL_DIR=str(tmp_path / "tools"),
        UV_TOOL_BIN_DIR=str(tmp_path / "bin"),
        TOLERANCE_ARENA_SOURCE=f"file://{repo}",
    )
    command = ["/bin/sh", str(ROOT / "install.sh"), "--yes", "--ref", tag]
    first = _run(command, cwd=tmp_path, env=env)
    assert first.returncode == 0, first.stdout + first.stderr
    assert "doctor: ok" in first.stdout
    assert re.search(r"arena sweep --angles-deg 0,30,45,60,90 --offsets-mm=-1.2", first.stdout)
    second = _run(command, cwd=tmp_path, env=env)
    assert second.returncode == 0, second.stdout + second.stderr
    gone = _run(["/bin/sh", str(ROOT / "install.sh"), "--uninstall"], cwd=tmp_path, env=env)
    assert gone.returncode == 0, gone.stdout + gone.stderr
    assert not (tmp_path / "bin" / "arena").exists()
