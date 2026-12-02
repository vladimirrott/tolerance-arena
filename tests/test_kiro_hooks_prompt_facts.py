# SPDX-License-Identifier: EUPL-1.2
"""The UserPromptSubmit facts hook (issue 42): facts only, never a guard."""

from __future__ import annotations

import io
import os
import re
import subprocess
import sys
import time
from contextlib import redirect_stdout
from pathlib import Path

import pytest

from tolerance_arena.kiro_hooks import prompt_facts

ROOT = Path(__file__).resolve().parents[1]
SCRIPTS = {
    "check-fast.sh": "MIN_TESTS=684\n",
    "check-geometry.sh": "MIN_TESTS=161\n",
    "check-agents.sh": "MIN_TESTS=332\n",
}
STATUS = (
    "# branch.oid 012345678901234567890123456789012345678\n"
    "# branch.head main\n"
    "1 .M N... 100644 100644 100644 abc abc .kiro/steering/testing.md\n"
    "? tests/test_new.py\n"
)


def fake_git(root: Path, *args: str) -> str | None:
    assert root == Path("/repo")
    return {
        ("rev-parse", "--short", "HEAD"): "b03ae56\n",
        ("status", "--porcelain=v2", "--branch", "--untracked-files=all"): STATUS,
    }.get(args)


def read_script(path: Path) -> str:
    return SCRIPTS[path.name]


def test_facts_name_the_short_sha_branch_dirty_count_and_three_floors():
    assert prompt_facts.collect_prompt_facts(
        Path("/repo"), git=fake_git, read_script=read_script
    ) == [
        "repo: b03ae56 on main, 2 uncommitted files",
        "floors: fast 684, geometry 161, agents 332",
    ]


def test_each_floor_is_read_from_its_own_script():
    changed = dict(SCRIPTS)
    changed["check-fast.sh"] = "MIN_TESTS=701\n"
    changed["check-geometry.sh"] = "MIN_TESTS=162\n"
    changed["check-agents.sh"] = "MIN_TESTS=333\n"
    facts = prompt_facts.collect_prompt_facts(
        Path("/repo"), git=fake_git, read_script=lambda path: changed[path.name]
    )
    assert facts[-1] == "floors: fast 701, geometry 162, agents 333"


@pytest.mark.parametrize("sha", ["b03ae5", "b03ae567", "not-a-sha", "zzzzzzz", ""])
def test_a_sha_that_is_not_the_seven_character_git_abbreviation_prints_nothing(sha):
    def git(root: Path, *args: str) -> str | None:
        return sha if args[:2] == ("rev-parse", "--short") else STATUS

    assert prompt_facts.collect_prompt_facts(Path("/repo"), git=git, read_script=read_script) == []


def test_a_detached_head_uses_the_detached_branch_marker():
    status = STATUS.replace("# branch.head main", "# branch.head (detached)")

    def git(root: Path, *args: str) -> str | None:
        return "b03ae56\n" if args[0] == "rev-parse" else status

    facts = prompt_facts.collect_prompt_facts(Path("/repo"), git=git, read_script=read_script)
    assert facts[0].startswith("repo: b03ae56 on (detached),")


def test_a_missing_branch_header_prints_nothing():
    status = STATUS.replace("# branch.head main\n", "")

    def git(root: Path, *args: str) -> str | None:
        return "b03ae56\n" if args[0] == "rev-parse" else status

    assert prompt_facts.collect_prompt_facts(Path("/repo"), git=git, read_script=read_script) == []


def test_a_status_failure_after_a_valid_sha_prints_nothing():
    def git(root: Path, *args: str) -> str | None:
        return "b03ae56\n" if args[0] == "rev-parse" else None

    assert prompt_facts.collect_prompt_facts(Path("/repo"), git=git, read_script=read_script) == []


def test_a_malformed_floor_is_not_read_as_a_number():
    def read(path: Path) -> str:
        return "MIN_TESTS=12junk\n" if path.name == "check-fast.sh" else SCRIPTS[path.name]

    assert prompt_facts.collect_prompt_facts(Path("/repo"), git=fake_git, read_script=read) == []


@pytest.mark.parametrize("name", sorted(SCRIPTS))
def test_one_missing_floor_suppresses_all_output(name):
    def read(path: Path) -> str:
        return "no floor here\n" if path.name == name else SCRIPTS[path.name]

    assert prompt_facts.collect_prompt_facts(Path("/repo"), git=fake_git, read_script=read) == []


def test_a_missing_script_suppresses_all_output():
    def read(path: Path) -> str:
        if path.name == "check-agents.sh":
            raise OSError("missing")
        return SCRIPTS[path.name]

    assert prompt_facts.collect_prompt_facts(Path("/repo"), git=fake_git, read_script=read) == []


def test_a_git_failure_prints_nothing():
    assert (
        prompt_facts.collect_prompt_facts(
            Path("/repo"), git=lambda root, *args: None, read_script=read_script
        )
        == []
    )


def test_git_output_fails_closed_on_errors_timeouts_and_nonzero_exit(monkeypatch):
    calls = []

    def failed(cmd, **kwargs):
        calls.append(kwargs["timeout"])
        return subprocess.CompletedProcess(cmd, 128, stdout="partial", stderr="fatal")

    monkeypatch.setattr(prompt_facts.subprocess, "run", failed)
    assert prompt_facts.git_output(Path("/repo"), "status") is None
    assert calls == [prompt_facts.GIT_TIMEOUT_S]
    assert 0 < prompt_facts.GIT_TIMEOUT_S < 1

    def error(cmd, **kwargs):
        raise OSError("git is absent")

    monkeypatch.setattr(prompt_facts.subprocess, "run", error)
    assert prompt_facts.git_output(Path("/repo"), "status") is None

    def late(cmd, **kwargs):
        raise subprocess.TimeoutExpired(cmd, kwargs["timeout"])

    monkeypatch.setattr(prompt_facts.subprocess, "run", late)
    assert prompt_facts.git_output(Path("/repo"), "status") is None


def test_outside_a_git_work_tree_prints_nothing(tmp_path):
    outside = tmp_path / "outside"
    outside.mkdir()
    assert prompt_facts.collect_prompt_facts(outside) == []


def test_emit_prints_at_most_five_lines_of_facts_and_exits_zero():
    out = io.StringIO()
    rc = prompt_facts.emit_prompt_facts(
        Path("/repo"), git=fake_git, read_script=read_script, stdout=out
    )
    lines = out.getvalue().splitlines()
    assert rc == 0
    assert len(lines) <= 5
    assert lines[0].startswith("repo: ")
    assert lines[1].startswith("floors: ")
    assert all(line.startswith(("repo: ", "floors: ")) for line in lines)


@pytest.mark.parametrize("failure", [RuntimeError("boom"), OSError("missing git")])
def test_any_collection_failure_prints_nothing_and_exits_zero(failure):
    def git(root: Path, *args: str) -> str | None:
        raise failure

    out = io.StringIO()
    rc = prompt_facts.emit_prompt_facts(Path("/repo"), git=git, read_script=read_script, stdout=out)
    assert (rc, out.getvalue()) == (0, "")


def test_a_stdout_failure_still_exits_zero():
    class BrokenOutput(io.StringIO):
        def write(self, text):
            raise OSError("closed pipe")

    assert (
        prompt_facts.emit_prompt_facts(
            Path("/repo"), git=fake_git, read_script=read_script, stdout=BrokenOutput()
        )
        == 0
    )


def test_no_facts_leave_stdout_empty():
    out = io.StringIO()
    rc = prompt_facts.emit_prompt_facts(
        Path("/repo"),
        git=lambda root, *args: None,
        read_script=read_script,
        stdout=out,
    )
    assert (rc, out.getvalue()) == (0, "")


def make_git_repo(tmp_path: Path) -> Path:
    root = tmp_path / "repo"
    (root / "scripts").mkdir(parents=True)
    for name, text in SCRIPTS.items():
        (root / "scripts" / name).write_text(text, encoding="utf-8")
    (root / "tracked.txt").write_text("clean\n", encoding="utf-8")
    subprocess.run(["git", "init", "-q", "-b", "main", str(root)], check=True)
    subprocess.run(["git", "-C", str(root), "add", "."], check=True)
    subprocess.run(
        [
            "git", "-C", str(root),
            "-c", "user.name=Test", "-c", "user.email=test@example.invalid",
            "commit", "-q", "-m", "initial",
        ],
        check=True,
    )  # fmt: skip
    return root


def test_real_git_facts_match_git_and_count_each_untracked_file(tmp_path):
    root = make_git_repo(tmp_path)
    (root / "tracked.txt").write_text("dirty\n", encoding="utf-8")
    untracked = root / "new" / "nested"
    untracked.mkdir(parents=True)
    (untracked / "one.py").write_text("", encoding="utf-8")
    (untracked / "two.py").write_text("", encoding="utf-8")

    facts = prompt_facts.collect_prompt_facts(root)

    sha = subprocess.check_output(
        ["git", "-C", str(root), "rev-parse", "--short", "HEAD"], text=True
    ).strip()
    assert re.fullmatch(r"[0-9a-f]{7}", sha)
    assert facts == [
        f"repo: {sha} on main, 3 uncommitted files",
        "floors: fast 684, geometry 161, agents 332",
    ]


def test_main_reads_the_current_work_tree_not_the_source_checkout(tmp_path, monkeypatch):
    root = make_git_repo(tmp_path)
    monkeypatch.chdir(root)
    out = io.StringIO()
    with redirect_stdout(out):
        rc = prompt_facts.main()
    sha = subprocess.check_output(
        ["git", "-C", str(root), "rev-parse", "--short", "HEAD"], text=True
    ).strip()
    assert rc == 0
    assert out.getvalue().splitlines() == [
        f"repo: {sha} on main, 0 uncommitted files",
        "floors: fast 684, geometry 161, agents 332",
    ]


def test_the_module_entrypoint_prints_nothing_and_exits_zero_outside_git(tmp_path):
    env = dict(os.environ)
    env["PYTHONPATH"] = str(ROOT / "src")
    done = subprocess.run(
        [sys.executable, "-m", "tolerance_arena.kiro_hooks.prompt_facts"],
        cwd=tmp_path,
        env=env,
        capture_output=True,
        text=True,
        timeout=1,
        check=False,
    )
    assert (done.returncode, done.stdout, done.stderr) == (0, "", "")


def test_the_wrapper_finishes_within_one_second_and_never_blocks():
    start = time.monotonic()
    done = subprocess.run(
        ["bash", "scripts/hook-prompt-facts.sh"],
        cwd=ROOT,
        capture_output=True,
        text=True,
        timeout=1,
        check=False,
    )
    elapsed = time.monotonic() - start
    assert elapsed < 1
    assert (done.returncode, done.stderr) == (0, "")
    lines = done.stdout.splitlines()
    assert len(lines) <= 5
    if (
        subprocess.run(
            ["git", "rev-parse", "--verify", "HEAD"], cwd=ROOT, capture_output=True, check=False
        ).returncode
        == 0
    ):
        assert lines[0].startswith("repo: ")
        assert lines[1].startswith("floors: ")
