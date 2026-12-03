# SPDX-License-Identifier: EUPL-1.2
"""install.sh and scripts/build-release.sh, run offline against a fake ``uv`` on a closed PATH.

The PATH of every run holds symlinks to a short list of system tools plus the fakes. A real
``uv``, ``git``, ``curl`` or ``sudo`` is never reachable, so no test can download or install
anything, and the log of the fakes shows exactly which commands the script ran.
"""

from __future__ import annotations

import fcntl
import hashlib
import os
import pty
import re
import select
import shutil
import stat
import subprocess
import termios
import time
import tomllib
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
INSTALL = ROOT / "install.sh"
BUILD_RELEASE = ROOT / "scripts" / "build-release.sh"
UV_INSTALLER_URL = "https://astral.sh/uv/install.sh"
REPO_URL = "https://github.com/vladimirrott/tolerance-arena"
SYSTEM_TOOLS = (
    "cat", "chmod", "cp", "cut", "date", "dirname", "basename", "env", "grep", "head", "id",
    "ln", "ls", "mkdir", "mktemp", "mv", "readlink", "rm", "sed", "sleep", "sort", "tail", "tee",
    "touch", "tr", "uname", "wc", "sha256sum", "tar", "gzip", "sh",
)  # fmt: skip

FAKE_UV = """#!/bin/sh
echo "uv $*" >> "$FAKE_LOG"
case "$1 $2" in
    "tool install")
        if [ "${FAKE_UV_INSTALL_RC:-0}" -ne 0 ]; then
            echo "error: fake install failed" >&2
            exit "$FAKE_UV_INSTALL_RC"
        fi
        mkdir -p "$FAKE_TOOL_BIN"
        cp "$FAKE_ARENA" "$FAKE_TOOL_BIN/arena"
        chmod +x "$FAKE_TOOL_BIN/arena"
        ;;
    "tool dir") echo "$FAKE_TOOL_BIN" ;;
    "tool uninstall") rm -f "$FAKE_TOOL_BIN/arena" ;;
    "build --out-dir")
        mkdir -p "$3"
        printf wheel > "$3/tolerance_arena-$FAKE_VERSION-py3-none-any.whl"
        printf sdist > "$3/tolerance_arena-$FAKE_VERSION.tar.gz"
        ;;
esac
exit 0
"""

FAKE_ARENA = """#!/bin/sh
echo "arena $*" >> "$FAKE_LOG"
if [ "${FAKE_ARENA_RC:-0}" -ne 0 ]; then
    echo "capability.kernel_distance_query: missing (fake)"
    echo "doctor: missing"
    exit "$FAKE_ARENA_RC"
fi
echo "ToleranceArena doctor"
echo "doctor: ok"
"""

FAKE_FETCH = """#!/bin/sh
echo "$FAKE_TOOL $*" >> "$FAKE_LOG"
out=""
while [ "$#" -gt 0 ]; do
    case "$1" in
        -o | -O) out="$2"; shift ;;
    esac
    shift
done
[ -n "$out" ] || exit 22
cat > "$out" <<'EOS'
#!/bin/sh
echo "fake uv installer ran" >> "$FAKE_LOG"
mkdir -p "$HOME/.local/bin"
cp "$FAKE_UV_SRC" "$HOME/.local/bin/uv"
chmod +x "$HOME/.local/bin/uv"
EOS
"""

FAKE_GIT = """#!/bin/sh
echo "git $*" >> "$FAKE_LOG"
case "$1" in
    rev-parse)
        case "$2" in
            --show-toplevel) echo "$PWD" ;;
            *) echo "0123456789abcdef0123456789abcdef01234567" ;;
        esac ;;
    status) ;;
    tag) echo "v$FAKE_VERSION" ;;
esac
exit 0
"""


def _executable(path: Path, text: str) -> Path:
    path.write_text(text, encoding="utf-8")
    path.chmod(path.stat().st_mode | stat.S_IXUSR)
    return path


class Sandbox:
    """A home directory, a closed PATH and the fakes the test asked for."""

    def __init__(self, root: Path, *, uv: bool, git: bool, curl: bool) -> None:
        self.root = root
        self.home = root / "home"
        self.home.mkdir()
        self.toolbox = root / "toolbox"
        self.toolbox.mkdir()
        for name in SYSTEM_TOOLS:
            found = shutil.which(name)
            assert found, f"the host lacks {name}"
            (self.toolbox / name).symlink_to(found)
        self.fakes = root / "fakes"
        self.fakes.mkdir()
        self.log = root / "fake.log"
        self.log.write_text("", encoding="utf-8")
        self.tool_bin = root / "tool-bin"
        self.arena_src = _executable(root / "arena-src", FAKE_ARENA)
        self.uv_src = _executable(root / "uv-src", FAKE_UV)
        if uv:
            _executable(self.fakes / "uv", FAKE_UV)
        if git:
            _executable(self.fakes / "git", FAKE_GIT)
        if curl:
            _executable(self.fakes / "curl", FAKE_FETCH.replace("$FAKE_TOOL", "curl"))
        self.env = {
            "HOME": str(self.home),
            "PATH": f"{self.fakes}:{self.toolbox}",
            "FAKE_LOG": str(self.log),
            "FAKE_TOOL_BIN": str(self.tool_bin),
            "FAKE_ARENA": str(self.arena_src),
            "FAKE_UV_SRC": str(self.uv_src),
            "FAKE_VERSION": _project_version(),
            "TERM": "dumb",
        }

    def calls(self) -> list[str]:
        return self.log.read_text(encoding="utf-8").splitlines()

    def run(self, script: Path, *args: str, extra: dict[str, str] | None = None):
        env = {**self.env, **(extra or {})}
        return subprocess.run(
            ["/bin/sh", str(script), *args],
            env=env,
            stdin=subprocess.DEVNULL,
            capture_output=True,
            text=True,
            timeout=60,
            check=False,
            start_new_session=True,  # no controlling terminal: /dev/tty cannot be opened
        )

    def run_on_a_terminal(self, answer: str, *args: str) -> tuple[int, str]:
        """Run install.sh with a controlling terminal that types ``answer`` when asked."""
        master, slave = pty.openpty()

        def attach() -> None:
            os.setsid()
            fcntl.ioctl(slave, termios.TIOCSCTTY, 0)

        proc = subprocess.Popen(
            ["/bin/sh", str(INSTALL), *args],
            env=self.env,
            stdin=slave,
            stdout=slave,
            stderr=slave,
            preexec_fn=attach,  # noqa: PLW1509 - the child needs its own session and terminal
            close_fds=True,
        )
        os.close(slave)
        output = b""
        typed = False
        deadline = time.monotonic() + 60
        while time.monotonic() < deadline:
            ready, _, _ = select.select([master], [], [], 0.2)
            if ready:
                try:
                    chunk = os.read(master, 4096)
                except OSError:
                    break
                if not chunk:
                    break
                output += chunk
                if not typed and b"[y/N]" in output:
                    os.write(master, (answer + "\n").encode())
                    typed = True
            elif proc.poll() is not None:
                break
        code = proc.wait(timeout=30)
        os.close(master)
        return code, output.decode("utf-8", "replace")


def _project_version() -> str:
    project = tomllib.loads((ROOT / "pyproject.toml").read_text(encoding="utf-8"))
    return str(project["project"]["version"])


@pytest.fixture
def sandbox(tmp_path: Path) -> Sandbox:
    return Sandbox(tmp_path, uv=True, git=True, curl=True)


def _bare(tmp_path: Path, *, uv: bool = False, git: bool = False, curl: bool = True) -> Sandbox:
    return Sandbox(tmp_path, uv=uv, git=git, curl=curl)


# --- install.sh: what it is --------------------------------------------------------------------


def test_the_installer_is_posix_sh_and_needs_no_privilege() -> None:
    text = INSTALL.read_text(encoding="utf-8")
    assert text.startswith("#!/bin/sh\n")
    assert "\nset -eu\n" in text
    # The text may say "no sudo". No line may run sudo, doas or su: the closed PATH of the run
    # tests holds none of them, so a call would fail those tests as well.
    assert not re.search(r"(^|[;&|(]|\$\()\s*(sudo|doas|su)\b", text, re.MULTILINE)
    assert not re.search(r"\|\s*(ba|da|z)?sh\b", text), "the installer pipes nothing into a shell"
    syntax = subprocess.run(["/bin/sh", "-n", str(INSTALL)], capture_output=True, text=True)
    assert syntax.returncode == 0, syntax.stderr
    assert not re.search(r"\[\[|^\s*function\b|<<<|^\s*local\b|\becho -e\b", text, re.MULTILINE)


def test_no_script_comment_starts_with_the_word_shellcheck() -> None:
    for script in (INSTALL, BUILD_RELEASE, ROOT / "scripts" / "check-install.sh"):
        for number, line in enumerate(script.read_text(encoding="utf-8").splitlines(), 1):
            assert not re.match(r"\s*#\s*shellcheck\b", line), f"{script.name}:{number}"


def test_the_installer_asks_uv_for_the_python_the_project_requires() -> None:
    """A source archive has no metadata until it is built, so uv would pick its newest Python."""
    project = tomllib.loads((ROOT / "pyproject.toml").read_text(encoding="utf-8"))
    assert project["project"]["requires-python"] == ">=3.12,<3.13"
    assert 'PYTHON_VERSION="3.12"' in INSTALL.read_text(encoding="utf-8")


def test_the_default_ref_is_the_tag_of_the_project_version() -> None:
    text = INSTALL.read_text(encoding="utf-8")
    assert f'DEFAULT_REF="v{_project_version()}"' in text
    assert f'INSTALLER_VERSION="{_project_version()}"' in text


# --- install.sh: flags -------------------------------------------------------------------------


def test_help_lists_every_flag_and_runs_nothing(sandbox: Sandbox) -> None:
    done = sandbox.run(INSTALL, "--help")
    assert done.returncode == 0
    for flag in ("--ref", "--yes", "--uninstall", "--help", "--version"):
        assert flag in done.stdout
    assert UV_INSTALLER_URL in done.stdout
    assert sandbox.calls() == []


def test_version_prints_the_installer_and_the_default_ref(sandbox: Sandbox) -> None:
    done = sandbox.run(INSTALL, "--version")
    assert done.returncode == 0
    assert _project_version() in done.stdout
    assert f"v{_project_version()}" in done.stdout
    assert sandbox.calls() == []


@pytest.mark.parametrize("flag", ["--frobnicate", "-x", "ref"])
def test_a_bad_flag_exits_2_with_usage_and_runs_nothing(sandbox: Sandbox, flag: str) -> None:
    done = sandbox.run(INSTALL, flag)
    assert done.returncode == 2
    assert "usage:" in done.stderr
    assert flag in done.stderr
    assert sandbox.calls() == []


def test_ref_needs_a_value(sandbox: Sandbox) -> None:
    done = sandbox.run(INSTALL, "--ref")
    assert done.returncode == 2
    assert "--ref needs a value" in done.stderr
    assert sandbox.calls() == []


# --- install.sh: uv present --------------------------------------------------------------------


def test_with_uv_it_installs_the_pinned_ref_runs_the_doctor_and_names_the_next_command(
    sandbox: Sandbox,
) -> None:
    done = sandbox.run(INSTALL, "--yes")
    assert done.returncode == 0, done.stderr
    version = _project_version()
    assert (
        f"uv tool install --force --python 3.12 --from git+{REPO_URL}@v{version} tolerance-arena"
        in sandbox.calls()
    )
    assert "arena doctor" in sandbox.calls()
    assert not any(call.startswith("curl") for call in sandbox.calls())
    assert "doctor: ok" in done.stdout
    assert "arena sweep --angles-deg 0,30,45,60,90 --offsets-mm=-1.2" in done.stdout
    assert "failure_found" in done.stdout


def test_ref_overrides_the_default_ref(sandbox: Sandbox) -> None:
    for form in (["--ref", "v9.9.9"], ["--ref=v9.9.9"]):
        sandbox.log.write_text("", encoding="utf-8")
        done = sandbox.run(INSTALL, "--yes", *form)
        assert done.returncode == 0, done.stderr
        assert f"--python 3.12 --from git+{REPO_URL}@v9.9.9 tolerance-arena" in " ".join(
            sandbox.calls()
        )


def test_a_second_run_gives_the_same_result(sandbox: Sandbox) -> None:
    first = sandbox.run(INSTALL, "--yes")
    sandbox.log.write_text("", encoding="utf-8")
    second = sandbox.run(INSTALL, "--yes")
    assert first.returncode == second.returncode == 0
    assert first.stdout == second.stdout
    assert sum("tool install" in call for call in sandbox.calls()) == 1


def test_without_git_it_installs_the_source_archive_of_the_ref(tmp_path: Path) -> None:
    box = _bare(tmp_path, uv=True, git=False)
    done = box.run(INSTALL, "--yes", "--ref", "v1.2.3")
    assert done.returncode == 0, done.stderr
    archive = f"{REPO_URL}/archive/v1.2.3.tar.gz"
    assert f"uv tool install --force --python 3.12 --from {archive} tolerance-arena" in box.calls()
    assert "git is not installed" in done.stdout


def test_the_source_can_be_a_mirror(sandbox: Sandbox) -> None:
    done = sandbox.run(INSTALL, "--yes", extra={"TOLERANCE_ARENA_SOURCE": "file:///mirror/repo"})
    assert done.returncode == 0, done.stderr
    assert "--from git+file:///mirror/repo@v" in " ".join(sandbox.calls())


def test_an_install_failure_stops_before_the_doctor(sandbox: Sandbox) -> None:
    done = sandbox.run(INSTALL, "--yes", extra={"FAKE_UV_INSTALL_RC": "1"})
    assert done.returncode == 1
    assert "fake install failed" in done.stderr
    assert "install failed" in done.stderr
    assert "docs/install.md" in done.stderr
    assert "arena doctor" not in sandbox.calls()
    assert "arena sweep" not in done.stdout


def test_a_failing_doctor_fails_the_installer_and_shows_what_it_said(sandbox: Sandbox) -> None:
    done = sandbox.run(INSTALL, "--yes", extra={"FAKE_ARENA_RC": "2"})
    assert done.returncode == 1
    assert "capability.kernel_distance_query: missing" in done.stdout + done.stderr
    assert "arena doctor failed" in done.stderr
    assert "arena sweep" not in done.stdout


def test_it_tells_the_user_when_the_tool_directory_is_not_on_the_path(sandbox: Sandbox) -> None:
    done = sandbox.run(INSTALL, "--yes")
    assert done.returncode == 0
    assert str(sandbox.tool_bin) in done.stdout
    assert "uv tool update-shell" in done.stdout


# --- install.sh: uv missing --------------------------------------------------------------------


def test_without_uv_and_without_a_terminal_it_refuses_and_downloads_nothing(
    tmp_path: Path,
) -> None:
    box = _bare(tmp_path)
    done = box.run(INSTALL)
    assert done.returncode == 1
    assert UV_INSTALLER_URL in done.stdout
    assert "--yes" in done.stderr
    assert not any(call.startswith("curl") for call in box.calls())


def test_without_uv_and_with_yes_it_prints_the_url_then_downloads_then_installs(
    tmp_path: Path,
) -> None:
    box = _bare(tmp_path)
    done = box.run(INSTALL, "--yes")
    assert done.returncode == 0, done.stderr + done.stdout
    assert UV_INSTALLER_URL in done.stdout
    curl_calls = [c for c in box.calls() if c.startswith("curl")]
    assert len(curl_calls) == 1 and curl_calls[0].endswith(UV_INSTALLER_URL)
    assert "-fsSL" in curl_calls[0]
    assert "fake uv installer ran" in box.calls()
    order = [c for c in box.calls() if c.startswith(("curl", "fake", "uv tool install"))]
    assert order[0].startswith("curl") and order[-1].startswith("uv tool install")
    assert "does not use sudo" in done.stdout
    assert (box.home / ".local" / "bin" / "uv").is_file()


def test_without_uv_it_falls_back_to_wget_when_there_is_no_curl(tmp_path: Path) -> None:
    box = _bare(tmp_path, curl=False)
    _executable(box.fakes / "wget", FAKE_FETCH.replace("$FAKE_TOOL", "wget"))
    done = box.run(INSTALL, "--yes")
    assert done.returncode == 0, done.stderr
    assert any(call.startswith("wget") and call.endswith(UV_INSTALLER_URL) for call in box.calls())
    assert "fake uv installer ran" in box.calls()


def test_without_uv_curl_or_wget_it_says_what_to_install(tmp_path: Path) -> None:
    box = _bare(tmp_path, curl=False)
    done = box.run(INSTALL, "--yes")
    assert done.returncode == 1
    assert "curl or wget" in done.stderr


def test_a_failed_uv_download_stops_the_installer(tmp_path: Path) -> None:
    box = _bare(tmp_path)
    _executable(box.fakes / "curl", '#!/bin/sh\necho "curl $*" >> "$FAKE_LOG"\nexit 22\n')
    done = box.run(INSTALL, "--yes")
    assert done.returncode == 1
    assert "could not download" in done.stderr
    assert not any(call.startswith("uv ") for call in box.calls())


def test_the_prompt_declines_on_n_and_accepts_on_y(tmp_path: Path) -> None:
    (tmp_path / "no").mkdir()
    (tmp_path / "yes").mkdir()
    no = _bare(tmp_path / "no")
    code, text = no.run_on_a_terminal("n")
    assert code == 1
    assert UV_INSTALLER_URL in text
    assert not any(call.startswith("curl") for call in no.calls())
    yes = _bare(tmp_path / "yes")
    code, text = yes.run_on_a_terminal("y")
    assert code == 0, text
    assert any(call.startswith("curl") for call in yes.calls())


# --- install.sh: uninstall ---------------------------------------------------------------------


def test_uninstall_removes_the_tool_and_leaves_uv(sandbox: Sandbox) -> None:
    sandbox.run(INSTALL, "--yes")
    sandbox.log.write_text("", encoding="utf-8")
    done = sandbox.run(INSTALL, "--uninstall")
    assert done.returncode == 0, done.stderr
    assert "uv tool uninstall tolerance-arena" in sandbox.calls()
    assert not any("tool install" in call for call in sandbox.calls())
    assert not (sandbox.tool_bin / "arena").exists()
    assert "uv itself is still installed" in done.stdout


def test_uninstall_without_uv_has_nothing_to_remove(tmp_path: Path) -> None:
    box = _bare(tmp_path)
    done = box.run(INSTALL, "--uninstall")
    assert done.returncode == 0
    assert "nothing to uninstall" in done.stdout
    assert box.calls() == []


# --- scripts/build-release.sh -----------------------------------------------------------------


def _release_checkout(root: Path, *, ref: str | None = None, dirty: bool = False) -> Path:
    """A throwaway git repository holding the three files the release script reads."""
    repo = root / "checkout"
    (repo / "scripts").mkdir(parents=True)
    version = _project_version()
    shutil.copy(ROOT / "pyproject.toml", repo / "pyproject.toml")
    shutil.copy(BUILD_RELEASE, repo / "scripts" / "build-release.sh")
    text = INSTALL.read_text(encoding="utf-8")
    if ref is not None:
        text = text.replace(f'DEFAULT_REF="v{version}"', f'DEFAULT_REF="{ref}"')
    (repo / "install.sh").write_text(text, encoding="utf-8")
    (repo / ".gitignore").write_text("dist/\n", encoding="utf-8")
    real_git = shutil.which("git")
    assert real_git
    env = {"HOME": str(root), "PATH": os.environ["PATH"]}
    for command in (
        ["init", "-q", "-b", "main"],
        ["add", "."],
        ["-c", "user.name=t", "-c", "user.email=t@example.invalid", "commit", "-q", "-m", "x"],
    ):
        subprocess.run([real_git, *command], cwd=repo, env=env, check=True, capture_output=True)
    if dirty:
        (repo / "stray.txt").write_text("not committed", encoding="utf-8")
    return repo


def _release_run(box: Sandbox, repo: Path, *args: str):
    real_git = shutil.which("git")
    assert real_git
    # The release script needs a real git for the tree check, so give it one beside the fakes.
    (box.fakes / "git").unlink(missing_ok=True)
    (box.fakes / "git").symlink_to(real_git)
    _executable(box.fakes / "gh", '#!/bin/sh\necho "gh $*" >> "$FAKE_LOG"\nexit 0\n')
    env = {**box.env, "GIT_CONFIG_GLOBAL": "/dev/null", "GIT_CONFIG_SYSTEM": "/dev/null"}
    return subprocess.run(
        ["/bin/bash", str(repo / "scripts" / "build-release.sh"), *args],
        cwd=repo,
        env=env,
        stdin=subprocess.DEVNULL,
        capture_output=True,
        text=True,
        timeout=60,
        check=False,
    )


def test_build_release_writes_checksums_and_prints_the_release_command(tmp_path: Path) -> None:
    (tmp_path / "box").mkdir()
    box = Sandbox(tmp_path / "box", uv=True, git=False, curl=False)
    repo = _release_checkout(tmp_path)
    done = _release_run(box, repo)
    assert done.returncode == 0, done.stderr + done.stdout
    version = _project_version()
    wheel = repo / "dist" / f"tolerance_arena-{version}-py3-none-any.whl"
    sdist = repo / "dist" / f"tolerance_arena-{version}.tar.gz"
    sums = (repo / "dist" / "SHA256SUMS").read_text(encoding="utf-8").splitlines()
    expected = sorted(
        f"{hashlib.sha256(p.read_bytes()).hexdigest()}  {p.name}" for p in (wheel, sdist)
    )
    assert sorted(sums) == expected
    command = f"gh release create v{version} "
    assert command in done.stdout
    for name in (wheel.name, sdist.name, "SHA256SUMS"):
        assert f"dist/{name}" in done.stdout
    assert "--repo vladimirrott/tolerance-arena" in done.stdout
    assert "--verify-tag" in done.stdout
    assert f"git tag -a v{version}" in done.stdout
    assert not any(call.startswith("gh ") for call in box.calls()), "the script uploads nothing"
    assert not any("curl" in call or "upload" in call for call in box.calls())


def test_build_release_refuses_a_dirty_tree(tmp_path: Path) -> None:
    (tmp_path / "box").mkdir()
    box = Sandbox(tmp_path / "box", uv=True, git=False, curl=False)
    repo = _release_checkout(tmp_path, dirty=True)
    done = _release_run(box, repo)
    assert done.returncode == 1
    assert "uncommitted" in done.stderr
    assert not (repo / "dist").exists()


def test_build_release_refuses_an_installer_that_names_another_version(tmp_path: Path) -> None:
    (tmp_path / "box").mkdir()
    box = Sandbox(tmp_path / "box", uv=True, git=False, curl=False)
    repo = _release_checkout(tmp_path, ref="v0.0.1")
    done = _release_run(box, repo)
    assert done.returncode == 1
    assert "DEFAULT_REF" in done.stderr
    assert not (repo / "dist").exists()


def test_build_release_clears_an_old_dist_before_it_builds(tmp_path: Path) -> None:
    (tmp_path / "box").mkdir()
    box = Sandbox(tmp_path / "box", uv=True, git=False, curl=False)
    repo = _release_checkout(tmp_path)
    (repo / "dist").mkdir()
    (repo / "dist" / "tolerance_arena-0.0.1-py3-none-any.whl").write_text("old")
    done = _release_run(box, repo)
    assert done.returncode == 0, done.stderr
    assert sorted(p.name for p in (repo / "dist").iterdir() if p.suffix) == sorted(
        [
            f"tolerance_arena-{_project_version()}-py3-none-any.whl",
            f"tolerance_arena-{_project_version()}.tar.gz",
        ]
    )


def test_build_release_without_uv_stops_with_a_message(tmp_path: Path) -> None:
    (tmp_path / "box").mkdir()
    box = Sandbox(tmp_path / "box", uv=False, git=False, curl=False)
    repo = _release_checkout(tmp_path)
    done = _release_run(box, repo)
    assert done.returncode == 2
    assert "uv is required" in done.stderr
