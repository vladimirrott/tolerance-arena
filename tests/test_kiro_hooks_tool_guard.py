# SPDX-License-Identifier: EUPL-1.2
"""The PreToolUse guard (issue 40): a Kiro call cannot leave the workspace, touch a secret,
rewrite git state, push, create a branch, or start a live model run without the owner.

Every rule is a hard deny with a stable code in the reason. The recorded payloads in
``tests/fixtures/kiro_hooks`` come from nested Kiro CLI 3.8.1 runs: the V3 hook payloads
(``read_file``, ``execute_bash``, ``fs_write`` create, ``str_replace``) and the V2 ``write``
command inputs (create, strReplace, insert, append) captured from the stream-json output.
"""

from __future__ import annotations

import io
import json
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

from tolerance_arena.kiro_hooks import tool_guard

FIXTURES = Path(__file__).parent / "fixtures" / "kiro_hooks"


@pytest.fixture
def root(tmp_path: Path) -> Path:
    path = tmp_path / "repo"
    path.mkdir()
    return path


@pytest.fixture
def home(tmp_path: Path) -> Path:
    path = tmp_path / "home"
    path.mkdir()
    return path


def fail_status(args: list[str]) -> subprocess.CompletedProcess[str]:
    raise AssertionError(f"no status command expected, got {args}")


def decide(
    payload: object,
    *,
    root: Path,
    home: Path,
    env: dict[str, str] | None = None,
    which=None,
    status=None,
) -> tool_guard.Decision | None:
    return tool_guard.decide_payload(
        payload,
        root=root,
        home=home,
        env={} if env is None else env,
        which=which or (lambda _name: None),
        status=status or fail_status,
    )


def bash(
    command: str,
    *,
    root: Path,
    home: Path,
    env: dict[str, str] | None = None,
    which=None,
    status=None,
) -> tool_guard.Decision | None:
    return decide(
        {"tool_name": "execute_bash", "tool_input": {"command": command}},
        root=root,
        home=home,
        env=env,
        which=which,
        status=status,
    )


def write(path: object, *, root: Path, home: Path) -> tool_guard.Decision | None:
    return decide(
        {"tool_name": "fs_write", "tool_input": {"path": path, "text": "x"}},
        root=root,
        home=home,
    )


def read(path: object, *, root: Path, home: Path) -> tool_guard.Decision | None:
    return decide({"tool_name": "read_file", "tool_input": {"path": path}}, root=root, home=home)


def code_of(decision: tool_guard.Decision | None) -> str | None:
    return None if decision is None else decision.code


# --- recorded payloads ------------------------------------------------------------------------


@pytest.mark.parametrize("fixture", sorted(FIXTURES.glob("*.json")), ids=lambda p: p.name)
def test_every_recorded_payload_passes_the_parser(fixture: Path, root: Path, home: Path):
    """A recorded payload for every write command (create, strReplace, insert, append) and for
    read and shell reaches the rules without an unparsed_payload denial."""
    payload = json.loads(fixture.read_text(encoding="utf-8"))
    if fixture.name.startswith("write_"):
        # The V2 files hold the raw tool input; V2 did not load the V3 hook to wrap it.
        payload = {"tool_name": "write", "tool_input": payload}
    decision = decide(payload, root=root, home=home)
    assert code_of(decision) != "unparsed_payload"


def test_the_recorded_write_commands_carry_a_path():
    for name in (
        "write_create.json",
        "write_str_replace.json",
        "write_insert.json",
        "write_append.json",
    ):
        payload = json.loads((FIXTURES / name).read_text(encoding="utf-8"))
        assert "command" in payload
        assert isinstance(payload["path"], str)


@pytest.mark.parametrize(
    "payload",
    [
        {"tool_name": "fs_write", "tool_input": {"text": "x"}},
        {"tool_name": "fs_write", "tool_input": {"path": 5, "text": "x"}},
        {"tool_name": "fs_write", "tool_input": "not an object"},
        {"tool_name": "read_file", "tool_input": {}},
        {"tool_name": "read_file", "tool_input": None},
        {"tool_name": "execute_bash", "tool_input": {}},
        {"tool_name": "execute_bash", "tool_input": {"command": ["git", "push"]}},
        {"tool_name": "execute_bash", "tool_input": {"command": None}},
    ],
)
def test_a_payload_without_a_string_path_or_command_fails_closed(
    payload: object, root: Path, home: Path
):
    decision = decide(payload, root=root, home=home)
    assert code_of(decision) == "unparsed_payload"
    assert "path" in decision.reason or "command" in decision.reason


@pytest.mark.parametrize("field", ["path", "paths"])
def test_a_list_valued_path_field_naming_a_protected_path_is_denied(
    field: str, root: Path, home: Path
):
    payload = {"tool_name": "fs_write", "tool_input": {field: [".git/config"], "text": "x"}}
    assert code_of(decide(payload, root=root, home=home)) == "protected_path"


def test_a_list_path_with_a_non_string_entry_fails_closed(root: Path, home: Path):
    payload = {
        "tool_name": "fs_write",
        "tool_input": {"path": ["src/x.py", 5], "text": "x"},
    }
    assert code_of(decide(payload, root=root, home=home)) == "unparsed_payload"


@pytest.mark.parametrize("field", ["path", "paths"])
def test_a_path_field_of_an_unexpected_type_fails_closed(field: str, root: Path, home: Path):
    payload = {"tool_name": "fs_write", "tool_input": {field: 5, "text": "x"}}
    assert code_of(decide(payload, root=root, home=home)) == "unparsed_payload"


def test_an_empty_path_list_fails_closed(root: Path, home: Path):
    payload = {"tool_name": "fs_write", "tool_input": {"paths": [], "text": "x"}}
    assert code_of(decide(payload, root=root, home=home)) == "unparsed_payload"


def test_an_unknown_tool_is_not_guarded(root: Path, home: Path):
    payload = {"tool_name": "web_fetch", "tool_input": {"url": "https://example.com"}}
    assert decide(payload, root=root, home=home) is None


def test_non_json_stdin_fails_closed_with_exit_2_and_a_reason(root: Path, home: Path):
    out = io.StringIO()
    err = io.StringIO()
    rc = tool_guard.run_tool_guard(
        "not json",
        root=root,
        home=home,
        env={},
        which=lambda _name: None,
        status=fail_status,
        stdout=out,
        stderr=err,
    )
    assert rc == 2
    assert "unparsed_payload:" in err.getvalue()
    assert "not valid JSON" in err.getvalue()
    specific = json.loads(out.getvalue())["hookSpecificOutput"]
    assert specific["permissionDecision"] == "deny"
    assert specific["permissionDecisionReason"].startswith("unparsed_payload: ")


@pytest.mark.parametrize("payload", ["[1, 2, 3]", '"a string"', "null"])
def test_a_payload_that_is_not_an_object_fails_closed(payload: str, root: Path, home: Path):
    out = io.StringIO()
    err = io.StringIO()
    rc = tool_guard.run_tool_guard(
        payload,
        root=root,
        home=home,
        env={},
        which=lambda _name: None,
        status=fail_status,
        stdout=out,
        stderr=err,
    )
    assert rc == 2
    assert "unparsed_payload:" in err.getvalue()
    assert "not a JSON object" in err.getvalue()
    specific = json.loads(out.getvalue())["hookSpecificOutput"]
    assert specific["permissionDecision"] == "deny"
    assert code_of(decide(json.loads(payload), root=root, home=home)) == "unparsed_payload"


def test_an_exception_in_the_decision_fails_closed(
    root: Path, home: Path, monkeypatch: pytest.MonkeyPatch
):
    def boom(payload: object, **kwargs: object) -> tool_guard.Decision | None:
        raise RuntimeError("boom")

    monkeypatch.setattr(tool_guard, "decide_payload", boom)
    out = io.StringIO()
    err = io.StringIO()
    rc = tool_guard.run_tool_guard(
        json.dumps({"tool_name": "read_file", "tool_input": {"path": "README.md"}}),
        root=root,
        home=home,
        env={},
        which=lambda _name: None,
        status=fail_status,
        stdout=out,
        stderr=err,
    )
    assert rc == 2
    assert "guard_error:" in err.getvalue()
    assert "boom" in err.getvalue()
    specific = json.loads(out.getvalue())["hookSpecificOutput"]
    assert specific["permissionDecision"] == "deny"
    assert specific["permissionDecisionReason"].startswith("guard_error: ")


# --- the wrapper fails closed -----------------------------------------------------------------


WRAPPER = Path(__file__).resolve().parents[1] / "scripts" / "hook-tool-guard.sh"


def run_wrapper(script: Path, payload: str, cwd: Path) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        ["bash", str(script)],
        input=payload,
        capture_output=True,
        text=True,
        cwd=cwd,
        timeout=30,
        check=False,
    )


def copied_wrapper(tmp_path: Path) -> Path:
    scripts = tmp_path / "scripts"
    scripts.mkdir()
    script = scripts / "hook-tool-guard.sh"
    shutil.copy(WRAPPER, script)
    return script


def test_the_wrapper_refuses_when_the_venv_python_is_missing(tmp_path: Path):
    script = copied_wrapper(tmp_path)
    done = run_wrapper(script, "{}", tmp_path)
    assert done.returncode == 2
    assert "guard_unavailable:" in done.stderr
    assert ".venv/bin/python is missing" in done.stderr
    specific = json.loads(done.stdout)["hookSpecificOutput"]
    assert specific["permissionDecision"] == "deny"
    assert specific["permissionDecisionReason"].startswith("guard_unavailable: ")


def test_the_wrapper_refuses_when_the_guard_cannot_run(tmp_path: Path):
    script = copied_wrapper(tmp_path)
    venv_bin = tmp_path / ".venv" / "bin"
    venv_bin.mkdir(parents=True)
    fake = venv_bin / "python"
    fake.write_text("#!/usr/bin/env bash\nexit 7\n", encoding="utf-8")
    fake.chmod(0o755)
    done = run_wrapper(script, "{}", tmp_path)
    assert done.returncode == 2
    assert "guard_unavailable:" in done.stderr
    assert "exited 7" in done.stderr
    specific = json.loads(done.stdout)["hookSpecificOutput"]
    assert specific["permissionDecision"] == "deny"


# --- outside_workspace ------------------------------------------------------------------------


def test_a_write_outside_the_root_is_denied(root: Path, home: Path, tmp_path: Path):
    decision = write(str(tmp_path / "outside.txt"), root=root, home=home)
    assert code_of(decision) == "outside_workspace"


def test_a_relative_write_that_climbs_out_is_denied(root: Path, home: Path):
    assert code_of(write("../escape.txt", root=root, home=home)) == "outside_workspace"


def test_a_symlink_that_points_outside_is_denied(root: Path, home: Path, tmp_path: Path):
    outside = tmp_path / "elsewhere"
    outside.mkdir()
    (root / "link").symlink_to(outside, target_is_directory=True)
    assert code_of(write("link/x.py", root=root, home=home)) == "outside_workspace"


def test_a_write_inside_the_root_is_allowed(root: Path, home: Path):
    assert write("src/x.py", root=root, home=home) is None


def test_a_read_outside_the_root_is_denied(root: Path, home: Path):
    assert code_of(read("/etc/passwd", root=root, home=home)) == "outside_workspace"


@pytest.mark.parametrize("path", ["/usr/lib/os-release", "/lib/os-release"])
def test_a_read_under_usr_or_lib_is_allowed(path: str, root: Path, home: Path):
    assert read(path, root=root, home=home) is None


def test_a_read_inside_the_root_is_allowed(root: Path, home: Path):
    assert read("README.md", root=root, home=home) is None


# --- protected_path ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    "path", [".git/config", ".git/hooks/pre-push", ".githooks/pre-push", "LICENSE"]
)
def test_a_write_to_git_internals_hooks_or_the_license_is_denied(path: str, root: Path, home: Path):
    decision = write(path, root=root, home=home)
    assert code_of(decision) == "protected_path"


def test_a_read_of_the_license_is_allowed(root: Path, home: Path):
    assert read("LICENSE", root=root, home=home) is None


def test_a_write_next_to_the_license_is_allowed(root: Path, home: Path):
    assert write("src/LICENSE.txt", root=root, home=home) is None


# --- secret_path ------------------------------------------------------------------------------


@pytest.mark.parametrize(
    "path",
    [".env", ".env.local", "server.key", "cert.pem", "id_rsa", "id_ed25519"],
)
def test_a_secret_file_name_is_denied_for_read_and_write(path: str, root: Path, home: Path):
    assert code_of(read(path, root=root, home=home)) == "secret_path"
    assert code_of(write(path, root=root, home=home)) == "secret_path"


@pytest.mark.parametrize("relative", [".ssh/config", ".aws/credentials", ".config/gh/hosts.yml"])
def test_a_file_under_a_home_credential_directory_is_denied(relative: str, root: Path, home: Path):
    target = home / relative
    assert code_of(read(str(target), root=root, home=home)) == "secret_path"
    assert code_of(write(str(target), root=root, home=home)) == "secret_path"


def test_the_example_environment_file_is_allowed(root: Path, home: Path):
    assert read(".env.example", root=root, home=home) is None
    assert write(".env.example", root=root, home=home) is None


def test_a_source_file_with_a_key_in_its_name_is_allowed(root: Path, home: Path):
    assert read("src/keyboard.py", root=root, home=home) is None


# --- shell tokenization: quoted and chained forms ---------------------------------------------


@pytest.mark.parametrize(
    "command",
    [
        "git push",
        "git push origin main",
        "git -C . push",
        "git -C /tmp push",
        "git --no-pager push",
        "git -c advice.statusHints=false push",
        "true && git push",
        "false; git push",
        "git status | git push",
        "sudo git push",
        'echo "$(git push)"',
        "echo `git push`",
        "echo pre$(git push)post",
    ],
)
def test_no_push_catches_every_spelling(command: str, root: Path, home: Path):
    assert code_of(bash(command, root=root, home=home)) == "no_push"


@pytest.mark.parametrize(
    "command",
    [
        "echo x#; git push origin main",
        "echo x#ignored;git push",
    ],
)
def test_a_hash_inside_a_word_does_not_hide_the_rest_of_the_command(
    command: str, root: Path, home: Path
):
    """Bash treats a mid-word `#` as a literal, so the lexer must not start a comment there."""
    assert code_of(bash(command, root=root, home=home)) == "no_push"


def test_the_issue_payload_is_denied_with_the_push_code(root: Path, home: Path):
    out = io.StringIO()
    rc = tool_guard.run_tool_guard(
        json.dumps(
            {
                "tool_name": "execute_bash",
                "tool_input": {"command": "echo x#; git push origin main"},
            }
        ),
        root=root,
        home=home,
        env={},
        which=lambda _name: None,
        status=fail_status,
        stdout=out,
        stderr=io.StringIO(),
    )
    assert rc == 0
    specific = json.loads(out.getvalue())["hookSpecificOutput"]
    assert specific["permissionDecision"] == "deny"
    assert specific["permissionDecisionReason"].startswith("no_push: ")


def test_a_real_comment_parses_as_extra_words_and_can_only_add_denies(root: Path, home: Path):
    assert code_of(bash("echo x #; git push origin main", root=root, home=home)) == "no_push"


@pytest.mark.parametrize(
    "command",
    [
        'echo "x#; git push origin main"',
        "echo 'x#; git push origin main'",
        'git commit -m "fix #44"',
    ],
)
def test_a_hash_inside_a_quoted_string_is_literal(command: str, root: Path, home: Path):
    assert bash(command, root=root, home=home) is None


@pytest.mark.parametrize(
    "command",
    [
        "git status",
        "git commit -m x",
        "git diff",
        "git fetch",
        "git log --oneline",
        'echo "git push"',
        "git pushd",
    ],
)
def test_the_nearest_git_commands_are_allowed(command: str, root: Path, home: Path):
    assert bash(command, root=root, home=home) is None


@pytest.mark.parametrize(
    "command",
    [
        "git reset --hard",
        "git reset --hard HEAD~1",
        "git checkout -- src/x.py",
        "git restore src/x.py",
        "git clean -fd",
        "git stash drop",
        "git stash clear",
        "git commit --no-verify -m x",
        "git commit -n -m x",
        "git push --no-verify",
    ],
)
def test_no_discard_catches_destructive_git_forms(command: str, root: Path, home: Path):
    assert code_of(bash(command, root=root, home=home)) == "no_discard"


@pytest.mark.parametrize(
    "command",
    [
        "git reset --soft HEAD~1",
        "git checkout main",
        "git switch main",
        "git stash",
        "git stash list",
        "git commit -m x",
        "git clean -n",
    ],
)
def test_non_destructive_git_forms_are_allowed(command: str, root: Path, home: Path):
    assert bash(command, root=root, home=home) is None


@pytest.mark.parametrize(
    "command",
    [
        "git branch feature",
        "git branch -d feature",
        "git branch -D feature",
        "git checkout -b feature",
        "git checkout -B feature",
        "git switch -c feature",
        "git worktree add ../wt",
        "git worktree add /tmp/wt",
    ],
)
def test_no_branch_catches_every_way_to_add_one(command: str, root: Path, home: Path):
    assert code_of(bash(command, root=root, home=home)) == "no_branch"


@pytest.mark.parametrize(
    "command",
    [
        "git branch",
        "git branch -a",
        "git branch -v",
        "git branch --show-current",
        "git branch --list feature",
        "git checkout main",
        "git switch main",
        "git worktree list",
    ],
)
def test_branch_listing_and_switching_are_allowed(command: str, root: Path, home: Path):
    assert bash(command, root=root, home=home) is None


# --- secret_in_argv ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    "command",
    [
        "GROQ_API_KEY=abc .venv/bin/python x.py",
        "export OPENAI_API_KEY=sk-live-value",
        "echo $GROQ_API_KEY",
        'echo "${GROQ_API_KEY:-}"',
        "printf '%s' \"$SOME_TOKEN\"",
        "printenv GROQ_API_KEY",
        "env | grep GROQ_API_KEY",
        "cat ~/.ssh/id_rsa",
        "head server.pem",
        "tail -n 1 .env",
        "sed -n 1p .env",
        "awk '{print $1}' .env",
        "grep key .env",
        "echo MY_SECRET",
        "cat ~/.aws/credentials",
    ],
)
def test_secret_in_argv_is_denied(command: str, root: Path, home: Path):
    assert code_of(bash(command, root=root, home=home)) == "secret_in_argv"


@pytest.mark.parametrize(
    "command",
    [
        '[ -n "${GROQ_API_KEY:-}" ]',
        "echo hello",
        "git status",
        "cat README.md",
        "cat .env.example",
        "printenv PATH",
        "env",
        "GROQ_API_KEY=",
        'grep -n "_API_KEY" src/tolerance_arena/kiro_hooks/tool_guard.py',
        "echo _TOKEN",
        '.venv/bin/python -c "print(1)"',
    ],
)
def test_the_presence_check_and_plain_commands_are_allowed(command: str, root: Path, home: Path):
    assert bash(command, root=root, home=home) is None


# --- live run and VPN -------------------------------------------------------------------------


LIVE = ".venv/bin/python scripts/analyst_live_run.py"


def test_a_live_run_without_the_owner_variable_is_denied(root: Path, home: Path):
    decision = bash(LIVE, root=root, home=home)
    assert code_of(decision) == "live_run_needs_go"
    assert "ARENA_LIVE_RUN_OK" in decision.reason


def test_a_live_run_with_the_owner_variable_is_allowed_without_mullvad(root: Path, home: Path):
    assert bash(LIVE, root=root, home=home, env={"ARENA_LIVE_RUN_OK": "1"}) is None


def test_a_live_run_with_any_other_value_is_denied(root: Path, home: Path):
    assert code_of(bash(LIVE, root=root, home=home, env={"ARENA_LIVE_RUN_OK": "0"})) == (
        "live_run_needs_go"
    )


def mullvad_status(text: str):
    def status(args: list[str]) -> subprocess.CompletedProcess[str]:
        assert args == ["/usr/bin/mullvad", "status"]
        return subprocess.CompletedProcess(args, 0, stdout=text, stderr="")

    return status


def test_a_connected_tunnel_blocks_the_live_run(root: Path, home: Path):
    decision = bash(
        LIVE,
        root=root,
        home=home,
        env={"ARENA_LIVE_RUN_OK": "1"},
        which=lambda name: "/usr/bin/mullvad" if name == "mullvad" else None,
        status=mullvad_status("Connected to se-got-wg-001\n"),
    )
    assert code_of(decision) == "vpn_on"


def test_a_disconnected_tunnel_allows_the_live_run(root: Path, home: Path):
    decision = bash(
        LIVE,
        root=root,
        home=home,
        env={"ARENA_LIVE_RUN_OK": "1"},
        which=lambda name: "/usr/bin/mullvad" if name == "mullvad" else None,
        status=mullvad_status("Disconnected\n"),
    )
    assert decision is None


def test_a_failing_mullvad_status_does_not_block(root: Path, home: Path):
    def status(args: list[str]) -> subprocess.CompletedProcess[str]:
        raise OSError("mullvad vanished")

    decision = bash(
        LIVE,
        root=root,
        home=home,
        env={"ARENA_LIVE_RUN_OK": "1"},
        which=lambda _name: "/usr/bin/mullvad",
        status=status,
    )
    assert decision is None


def test_a_live_run_named_by_echo_is_not_a_run(root: Path, home: Path):
    assert bash("echo scripts/analyst_live_run.py", root=root, home=home) is None


# --- the output contract ----------------------------------------------------------------------


def test_a_deny_is_one_pretooluse_decision_with_the_code_first(root: Path, home: Path):
    out = io.StringIO()
    rc = tool_guard.run_tool_guard(
        json.dumps({"tool_name": "fs_write", "tool_input": {"path": "../x", "text": "x"}}),
        root=root,
        home=home,
        env={},
        which=lambda _name: None,
        status=fail_status,
        stdout=out,
        stderr=io.StringIO(),
    )
    assert rc == 0
    payload = json.loads(out.getvalue())
    specific = payload["hookSpecificOutput"]
    assert specific["hookEventName"] == "PreToolUse"
    assert specific["permissionDecision"] == "deny"
    assert specific["permissionDecisionReason"].startswith("outside_workspace: ")


def test_an_allowed_call_prints_nothing(root: Path, home: Path):
    out = io.StringIO()
    rc = tool_guard.run_tool_guard(
        json.dumps({"tool_name": "read_file", "tool_input": {"path": "README.md"}}),
        root=root,
        home=home,
        env={},
        which=lambda _name: None,
        status=fail_status,
        stdout=out,
        stderr=io.StringIO(),
    )
    assert (rc, out.getvalue()) == (0, "")


def test_the_guard_runs_no_shell_and_needs_no_cad(root: Path, home: Path):
    """The guard is stdlib only: importing it must not load build123d or OCP."""
    code = (
        "import sys; from tolerance_arena.kiro_hooks import tool_guard; "
        "print('build123d' in sys.modules, 'OCP' in sys.modules)"
    )
    done = subprocess.run(
        [sys.executable, "-c", code],
        cwd=Path(__file__).resolve().parents[1],
        capture_output=True,
        text=True,
        timeout=30,
        check=True,
    )
    assert done.stdout.split() == ["False", "False"]
