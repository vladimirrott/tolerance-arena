# SPDX-License-Identifier: EUPL-1.2
"""PreToolUse guard: a Kiro call cannot leave the workspace, touch a secret, rewrite git
state, push, create a branch, or start a live model run without the owner's go-ahead.

`scripts/hook-tool-guard.sh` execs this module with the venv Python. Every rule is a hard
deny with a stable code and a reason Kiro can act on: issue 40 measured that Kiro shows the
model only a deny reason, so there are no advisory rules. The module imports only the
standard library, so a non-matching call answers well inside the 300 ms budget.
"""

from __future__ import annotations

import json
import re
import shlex
import shutil
import subprocess
import sys
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import TextIO

READ_TOOLS = frozenset({"read_file", "read"})
# The V3 edit commands of the write tool are `str_replace`; V2 names the write tool `write`.
WRITE_TOOLS = frozenset({"fs_write", "str_replace", "write"})
SHELL_TOOLS = frozenset({"execute_bash", "shell"})

LIVE_RUN_SCRIPT = "scripts/analyst_live_run.py"
LIVE_RUN_OK_ENV = "ARENA_LIVE_RUN_OK"
VPN_TIMEOUT_S = 2.0
SECRET_SUFFIXES = ("_API_KEY", "_TOKEN", "_SECRET")
SECRET_COMMANDS = frozenset(
    {"echo", "printf", "printenv", "env", "cat", "head", "tail", "sed", "awk", "grep"}
)
SYSTEM_READ_ROOTS = tuple(path.resolve() for path in (Path("/usr"), Path("/lib")))

_ASSIGNMENT = re.compile(r"^([A-Za-z_][A-Za-z0-9_]*)=(.*)$", re.DOTALL)
_VARIABLE_NAME = re.compile(r"[A-Za-z_][A-Za-z0-9_]*")
_CONNECTED = re.compile(r"\bconnected\b", re.IGNORECASE)
_SHELL_KEYWORDS = frozenset(
    {
        "if",
        "then",
        "elif",
        "else",
        "while",
        "until",
        "do",
        "done",
        "time",
        "!",
        "{",
        "}",
        "coproc",
        "function",
        "select",
        "for",
        "case",
        "esac",
        "in",
    }
)
_WRAPPERS = frozenset({"sudo", "command", "builtin", "env", "nice", "nohup", "time"})
_WRAPPER_ARG_OPTIONS = frozenset({"-u", "-g", "-h", "-p", "-C", "-T", "-R", "-n"})
_GIT_ARG_OPTIONS = frozenset(
    {"-C", "-c", "--git-dir", "--work-tree", "--namespace", "--super-prefix", "--config-env"}
)

Which = Callable[[str], str | None]
Status = Callable[[Sequence[str]], subprocess.CompletedProcess[str]]


@dataclass(frozen=True)
class Decision:
    """One hard deny: a stable code and the sentence Kiro shows the model."""

    code: str
    reason: str


def _deny(code: str, message: str) -> Decision:
    return Decision(code=code, reason=f"{code}: {message}")


def _is_under(path: Path, directory: Path) -> bool:
    return path == directory or directory in path.parents


def _resolve(raw: str, root: Path, home: Path) -> Path:
    if raw == "~":
        path = home
    elif raw.startswith("~/"):
        path = home / raw[2:]
    else:
        path = Path(raw)
    if not path.is_absolute():
        path = root / path
    return path.resolve()


def _is_secret_path(path: Path, home: Path) -> bool:
    name = path.name
    if name == ".env" or (name.startswith(".env.") and name != ".env.example"):
        return True
    if name.endswith((".key", ".pem")) or name.startswith("id_"):
        return True
    return any(_is_under(path, home / part) for part in (".ssh", ".aws", ".config"))


def _is_protected(path: Path, root: Path) -> bool:
    return (
        _is_under(path, root / ".git")
        or _is_under(path, root / ".githooks")
        or path == root / "LICENSE"
    )


def _path_decision(tool: str, raw: str, root: Path, home: Path) -> Decision | None:
    path = _resolve(raw, root, home)
    if _is_secret_path(path, home):
        return _deny(
            "secret_path",
            f"{path} may hold credentials; use a non-secret file and never read or write it",
        )
    if tool in WRITE_TOOLS:
        if _is_protected(path, root):
            return _deny(
                "protected_path",
                f"{path} is git state, a git hook or the license; Kiro may not modify it",
            )
        if not _is_under(path, root):
            return _deny(
                "outside_workspace",
                f"{path} resolves outside the repository root {root}; write inside the workspace",
            )
        return None
    if not _is_under(path, root) and not any(
        _is_under(path, allowed) for allowed in SYSTEM_READ_ROOTS
    ):
        return _deny(
            "outside_workspace",
            f"{path} is outside the repository root; only /usr and /lib are readable outside it",
        )
    return None


def _extract_substitutions(text: str) -> tuple[str, list[str]]:
    """Replace `$(...)` and backtick spans with spaces and return their contents.

    Quoted command substitution still runs in the shell, so the scanner looks inside double
    quotes too. Single quotes are literal.
    """
    out: list[str] = []
    inner: list[str] = []
    i = 0
    quote: str | None = None
    while i < len(text):
        char = text[i]
        if quote == "'":
            out.append(char)
            if char == "'":
                quote = None
            i += 1
            continue
        if char == "'":
            quote = "'"
            out.append(char)
            i += 1
            continue
        if char == '"':
            quote = None if quote == '"' else '"'
            out.append(char)
            i += 1
            continue
        if char == "`":
            end = text.find("`", i + 1)
            if end == -1:
                out.append(char)
                i += 1
                continue
            inner.append(text[i + 1 : end])
            out.append(" ")
            i = end + 1
            continue
        if char == "$" and i + 1 < len(text) and text[i + 1] == "(":
            depth = 1
            j = i + 2
            inner_quote: str | None = None
            while j < len(text) and depth:
                current = text[j]
                if inner_quote is not None:
                    if current == inner_quote:
                        inner_quote = None
                elif current in "'\"":
                    inner_quote = current
                elif current == "(":
                    depth += 1
                elif current == ")":
                    depth -= 1
                    if depth == 0:
                        break
                j += 1
            if depth == 0:
                inner.append(text[i + 2 : j])
                out.append(" ")
                i = j + 1
                continue
        if char == "\n" and quote is None:
            out.append(" ; ")
            i += 1
            continue
        out.append(char)
        i += 1
    return "".join(out), inner


def _split_simple(text: str) -> list[list[str]]:
    lexer = shlex.shlex(text, posix=True, punctuation_chars=";&|()")
    lexer.whitespace_split = True
    # Bash treats `#` as a comment only at the start of a word. shlex defaults to treating a
    # mid-word `#` as a comment, which hid the rest of `echo x#; git push` from the rules. With no
    # comment character the lexer keeps the whole command; a real comment becomes extra words,
    # which can only add denies.
    lexer.commenters = ""
    commands: list[list[str]] = []
    current: list[str] = []
    for token in lexer:
        if token and all(char in ";&|()" for char in token):
            if current:
                commands.append(current)
                current = []
            continue
        current.append(token)
    if current:
        commands.append(current)
    return commands


def simple_commands(command: str) -> list[list[str]]:
    """Tokenize a shell command into simple commands, including command substitutions."""
    outer, substitutions = _extract_substitutions(command)
    commands = _split_simple(outer)
    for text in substitutions:
        commands.extend(simple_commands(text))
    return commands


def _is_assignment(word: str) -> bool:
    return _ASSIGNMENT.match(word) is not None


def _command_words(words: Sequence[str]) -> list[str]:
    """Drop shell keywords, environment assignments and transparent wrappers."""
    remaining = list(words)
    changed = True
    while changed and remaining:
        changed = False
        while remaining and (remaining[0] in _SHELL_KEYWORDS or _is_assignment(remaining[0])):
            remaining.pop(0)
            changed = True
        if remaining and Path(remaining[0]).name in _WRAPPERS:
            remaining.pop(0)
            changed = True
            while remaining and (_is_assignment(remaining[0]) or remaining[0].startswith("-")):
                option = remaining.pop(0)
                if option in _WRAPPER_ARG_OPTIONS and remaining:
                    remaining.pop(0)
    return remaining


def _git_subcommand(words: Sequence[str]) -> tuple[str, list[str]] | None:
    if not words or Path(words[0]).name not in {"git", "git.exe"}:
        return None
    index = 1
    while index < len(words):
        word = words[index]
        if word in _GIT_ARG_OPTIONS:
            index += 2
            continue
        if word.startswith("-"):
            index += 1
            continue
        return word, list(words[index + 1 :])
    return None


def _short_option_has(args: Sequence[str], letter: str) -> bool:
    return any(
        arg.startswith("-") and not arg.startswith("--") and letter in arg[1:] for arg in args
    )


def _git_decision(subcommand: str, args: Sequence[str]) -> Decision | None:
    # `--no-verify` on any git command, and `git commit -n`, skip the repository hooks.
    if "--no-verify" in args or (subcommand == "commit" and _short_option_has(args, "n")):
        return _deny(
            "no_discard",
            "--no-verify skips the repository hooks; let the hooks run",
        )
    if subcommand == "push":
        return _deny(
            "no_push",
            "this repository has no push target; the owner integrates the commits",
        )
    if subcommand == "reset" and "--hard" in args:
        return _deny("no_discard", "git reset --hard discards the working tree; keep the state")
    if subcommand == "checkout" and "--" in args:
        return _deny("no_discard", "git checkout -- discards file changes; keep the state")
    if subcommand == "restore":
        return _deny("no_discard", "git restore discards file changes; keep the state")
    if subcommand == "clean" and not ("--dry-run" in args or _short_option_has(args, "n")):
        return _deny("no_discard", "git clean deletes untracked files; keep the state")
    if subcommand == "stash" and any(arg in {"drop", "clear"} for arg in args):
        return _deny("no_discard", "git stash drop and clear discard saved work")
    if subcommand == "branch":
        if any(
            arg in {"-d", "-D", "--delete"}
            or (
                arg.startswith("-")
                and not arg.startswith("--")
                and ("d" in arg[1:] or "D" in arg[1:])
            )
            for arg in args
        ):
            return _deny("no_branch", "this repository keeps one branch; do not delete one")
        if "--list" in args or "-l" in args:
            return None
        if any(not arg.startswith("-") for arg in args):
            return _deny("no_branch", "this repository keeps one branch; do not create one")
    if subcommand == "checkout" and any(arg in {"-b", "-B", "--orphan"} for arg in args):
        return _deny("no_branch", "this repository keeps one branch; do not create one")
    if subcommand == "switch" and any(arg in {"-c", "-C", "--orphan"} for arg in args):
        return _deny("no_branch", "this repository keeps one branch; do not create one")
    if subcommand == "worktree" and "add" in args:
        return _deny("no_branch", "this repository keeps one worktree; do not add one")
    return None


def _names_secret_variable(text: str) -> bool:
    return any(
        len(name) > len(suffix) and name.endswith(suffix)
        for name in _VARIABLE_NAME.findall(text)
        for suffix in SECRET_SUFFIXES
    )


def _is_secret_path_token(token: str, root: Path, home: Path) -> bool:
    if not token or token.startswith("-"):
        return False
    return _is_secret_path(_resolve(token, root, home), home)


def _secret_argv_decision(words: Sequence[str], root: Path, home: Path) -> Decision | None:
    for word in words:
        match = _ASSIGNMENT.match(word)
        if match and match.group(1).endswith("_API_KEY") and match.group(2):
            return _deny(
                "secret_in_argv",
                "an API key value must not appear in argv; set it in the environment and "
                'check it with [ -n "${GROQ' + '_API_KEY:-}" ]',
            )
    command = _command_words(words)
    if not command or Path(command[0]).name not in SECRET_COMMANDS:
        return None
    for argument in command[1:]:
        if _names_secret_variable(argument) or _is_secret_path_token(argument, root, home):
            return _deny(
                "secret_in_argv",
                "a credential name or secret path must not appear in argv; use a presence "
                'check such as [ -n "${GROQ' + '_API_KEY:-}" ]',
            )
    return None


def _runs_live_script(words: Sequence[str]) -> bool:
    for index, word in enumerate(words):
        if word == LIVE_RUN_SCRIPT or word.endswith("/" + LIVE_RUN_SCRIPT):
            if index == 0:
                return True
            for previous in words[:index]:
                name = Path(previous).name
                if name.startswith("python") or name in {"uv", "uvx", "bash", "sh", "zsh"}:
                    return True
    return False


def _vpn_connected(which: Which, status: Status) -> bool:
    executable = which("mullvad")
    if executable is None:
        return False
    try:
        done = status([executable, "status"])
    except (OSError, subprocess.TimeoutExpired):
        return False
    return _CONNECTED.search(done.stdout) is not None


def _shell_decision(
    command: str,
    *,
    root: Path,
    home: Path,
    env: Mapping[str, str],
    which: Which,
    status: Status,
) -> Decision | None:
    for words in simple_commands(command):
        secret = _secret_argv_decision(words, root, home)
        if secret is not None:
            return secret
        command_words = _command_words(words)
        git = _git_subcommand(command_words)
        if git is not None:
            decision = _git_decision(git[0], git[1])
            if decision is not None:
                return decision
        if _runs_live_script(command_words):
            if env.get(LIVE_RUN_OK_ENV) != "1":
                return _deny(
                    "live_run_needs_go",
                    "a live analyst run calls the paid provider; the owner sets "
                    f"{LIVE_RUN_OK_ENV}=1 in the shell that starts Kiro",
                )
            if _vpn_connected(which, status):
                return _deny(
                    "vpn_on",
                    "mullvad reports a connected tunnel; Groq refuses VPN exit addresses, "
                    "so disconnect first",
                )
    return None


PATH_FIELDS = ("path", "paths")
FAIL_CLOSED_CODES = frozenset({"unparsed_payload", "guard_error"})


def _path_fields(tool: str, tool_input: dict[str, object]) -> list[str] | Decision:
    """Every path the payload carries, or the deny for a field the guard cannot read."""
    raw_paths: list[str] = []
    for field in PATH_FIELDS:
        if field not in tool_input:
            continue
        value = tool_input[field]
        if isinstance(value, str):
            raw_paths.append(value)
        elif isinstance(value, list) and value and all(isinstance(item, str) for item in value):
            raw_paths.extend(value)
        else:
            return _deny(
                "unparsed_payload",
                f"{tool} needs tool_input.{field} to be a path string or a list of path strings",
            )
    if not raw_paths:
        return _deny("unparsed_payload", f"{tool} needs a string tool_input.path")
    return raw_paths


def decide_payload(
    payload: object,
    *,
    root: Path,
    home: Path,
    env: Mapping[str, str],
    which: Which,
    status: Status,
) -> Decision | None:
    """The deny for one parsed hook payload, or None when the call may proceed."""
    if not isinstance(payload, dict):
        return _deny(
            "unparsed_payload", "the hook payload is not a JSON object; the guard refuses the call"
        )
    tool = payload.get("tool_name")
    if not isinstance(tool, str):
        return None
    tool_input = payload.get("tool_input")
    if tool in READ_TOOLS or tool in WRITE_TOOLS:
        if not isinstance(tool_input, dict):
            return _deny(
                "unparsed_payload", f"{tool} needs an object tool_input with a string path"
            )
        paths = _path_fields(tool, tool_input)
        if isinstance(paths, Decision):
            return paths
        resolved_root = root.resolve()
        resolved_home = home.resolve()
        for raw_path in paths:
            decision = _path_decision(tool, raw_path, resolved_root, resolved_home)
            if decision is not None:
                return decision
        return None
    if tool in SHELL_TOOLS:
        if not isinstance(tool_input, dict):
            return _deny(
                "unparsed_payload",
                f"{tool} needs an object tool_input with a string command",
            )
        command = tool_input.get("command")
        if not isinstance(command, str):
            return _deny("unparsed_payload", f"{tool} needs a string tool_input.command")
        return _shell_decision(
            command, root=root.resolve(), home=home.resolve(), env=env, which=which, status=status
        )
    return None


def _emit_deny(decision: Decision, stdout: TextIO) -> None:
    print(
        json.dumps(
            {
                "hookSpecificOutput": {
                    "hookEventName": "PreToolUse",
                    "permissionDecision": "deny",
                    "permissionDecisionReason": decision.reason,
                }
            }
        ),
        file=stdout,
    )


def _refuse(decision: Decision, stdout: TextIO, stderr: TextIO) -> int:
    """A guard that cannot evaluate a call refuses it: deny JSON, a reason, and exit 2."""
    _emit_deny(decision, stdout)
    print(decision.reason, file=stderr)
    return 2


def run_tool_guard(
    stdin_text: str,
    *,
    root: Path,
    home: Path,
    env: Mapping[str, str],
    which: Which,
    status: Status,
    stdout: TextIO,
    stderr: TextIO,
) -> int:
    """Read one hook payload and print a PreToolUse deny when a rule fires.

    A rule deny exits 0 with the deny JSON, which Kiro reads. A payload the guard cannot parse or
    evaluate exits 2 with the deny JSON on stdout and the reason on stderr, so Kiro refuses the
    call instead of warning and running it.
    """
    try:
        payload: object = json.loads(stdin_text)
    except (json.JSONDecodeError, UnicodeDecodeError):
        return _refuse(
            _deny("unparsed_payload", "stdin is not valid JSON; the guard refuses the call"),
            stdout,
            stderr,
        )
    try:
        decision = decide_payload(
            payload, root=root, home=home, env=env, which=which, status=status
        )
    except Exception as exc:
        return _refuse(
            _deny("guard_error", f"the guard could not evaluate the call: {exc}"),
            stdout,
            stderr,
        )
    if decision is None:
        return 0
    if decision.code in FAIL_CLOSED_CODES:
        return _refuse(decision, stdout, stderr)
    _emit_deny(decision, stdout)
    return 0


def _run_status(args: Sequence[str]) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        args,
        capture_output=True,
        text=True,
        timeout=VPN_TIMEOUT_S,
        check=False,
    )


def main() -> int:
    root = Path(__file__).resolve().parents[3]
    return run_tool_guard(
        sys.stdin.read(),
        root=root,
        home=Path.home(),
        env=sys.modules["os"].environ,
        which=shutil.which,
        status=_run_status,
        stdout=sys.stdout,
        stderr=sys.stderr,
    )


if __name__ == "__main__":
    raise SystemExit(main())
