# SPDX-License-Identifier: EUPL-1.2
"""Text helpers for the bring-your-own-STEP page (issue 55): command blocks and a number audit.

The page ``docs/bring-your-own-step.md`` quotes the printed output of real runs. These helpers read
the page, the recorded transcript and the committed sample files with no kernel, so a fast test can
compare them, and the native test can compare the same page with a live run.

A *command block* is a fenced ``console`` block that starts with ``$ arena ...`` (or ``$ python
...``), holds the printed lines and ends with ``[exit N]``. The *number audit* lists every number
of the page that no printed line, no committed sample file and no constant of the code explains.
"""

from __future__ import annotations

import math
import re
from collections.abc import Callable, Iterable
from dataclasses import dataclass

FENCE = "```"
_EXIT = re.compile(r"\[exit (\d+)\]")
_DIGEST = re.compile(r"\b[0-9a-f]{12,}\b")
_DATE = re.compile(r"\b\d{4}-\d{2}-\d{2}(?:T\d{2}:\d{2}:\d{2})?\b")
_REFERENCE = re.compile(r"(?:\bissues? |#)\d+(?:(?:, | and )\d+)*")
_NUMBER = re.compile(r"(?<![\w.])-?\d+(?:,\d{3})*(?:\.\d+)?(?:[eE][-+]?\d+)?(?![\w])")
_FLOAT = re.compile(r"-?\d+\.\d+(?:[eE][-+]?\d+)?")
_LATENCY = re.compile(r"latency_s: \S+")
_NESTED_SIZE = re.compile(r"(file: nested\.step\n)size_bytes: \d+")
_GLB_HASH = re.compile(r"(\.glb sha256=)[0-9a-f]{64}")

_WRITTEN = re.compile(r"^(size_bytes|sha256): .*$")
VARYING_WRITTEN = r"\1: <varies>"
VARYING_LATENCY = "latency_s: <varies>"
VARYING_GLB = r"\1<varies>"


@dataclass(frozen=True)
class Block:
    """One command of the page: the command line, the printed lines and the exit status."""

    command: str
    lines: tuple[str, ...]
    exit_code: int


def command_blocks(text: str) -> list[Block]:
    """Every ``console`` block of ``text`` that holds one ``$ arena`` command, in page order."""
    blocks: list[Block] = []
    inside: list[str] | None = None
    for line in text.splitlines():
        if inside is None:
            if line.strip() == f"{FENCE}console":
                inside = []
            continue
        if line.strip() == FENCE:
            blocks.append(_block(inside))
            inside = None
        else:
            inside.append(line)
    assert inside is None, "a console block is not closed"
    return blocks


def _block(body: list[str]) -> Block:
    assert body and body[0].startswith(("$ arena ", "$ python ")), (
        f"a console block must start with $ arena or $ python: {body[:1]}"
    )
    last = _EXIT.fullmatch(body[-1]) if len(body) > 1 else None
    assert last is not None, f"a console block must end with [exit N]: {body[0]}"
    return Block(body[0][2:], tuple(body[1:-1]), int(last.group(1)))


def normalise(line: str, *, written_file: bool = False) -> str:
    """``line`` with the values that vary from run to run replaced and floats rounded to 9 places.

    The latency of a search and the digest of a glTF file change with the machine and the kernel
    build. A kernel distance may differ in its last digits on another CPU, so a decimal number is
    compared to nine places. ``written_file`` is true for the output of ``inspect`` on a STEP file
    that the kernel wrote in the run: its size and digest depend on the kernel build.
    """
    line = _LATENCY.sub(VARYING_LATENCY, line)
    line = _GLB_HASH.sub(VARYING_GLB, line)
    if written_file:
        line = _WRITTEN.sub(VARYING_WRITTEN, line)
    # ``+ 0.0`` turns a negative zero, which rounding gives to -4e-16, into a plain zero.
    return _FLOAT.sub(lambda match: repr(round(float(match.group()), 9) + 0.0), line)


def numbers_in(text: str) -> list[str]:
    """The number tokens of ``text``: no digest, date, issue reference or word that holds digits."""
    for pattern in (_DIGEST, _DATE, _REFERENCE):
        text = pattern.sub(" ", text)
    return [token.replace(",", "") for token in _NUMBER.findall(text)]


def _decimals(token: str) -> int | None:
    """Digits after the point of a plain decimal, ``None`` for an integer or an exponent form."""
    if "e" in token.lower():
        return None
    return len(token.split(".")[1]) if "." in token else 0


def explains(token: str, values: Iterable[float]) -> bool:
    """True when a value of ``values`` is the number ``token`` writes, to the digits it writes."""
    wanted = float(token)
    places = _decimals(token)
    for value in values:
        if places is None:
            if math.isclose(value, wanted, rel_tol=1e-9, abs_tol=0.0):
                return True
        elif places == 0:
            if value == wanted:
                return True
        elif round(value, places) == wanted:
            return True
    return False


def unexplained(text: str, values: Iterable[float]) -> list[str]:
    """The number tokens of ``text`` that no value of ``values`` explains, without repeats.

    The values that change from run to run (the latency of a search and the size of the file that
    the kernel writes) are left out of the page text first, as :func:`normalise` leaves them out of
    a printed line.
    """
    text = _NESTED_SIZE.sub(r"\1size_bytes:", _LATENCY.sub("latency_s:", text))
    known = list(values)
    missing: list[str] = []
    for token in numbers_in(text):
        if token not in missing and not explains(token, known):
            missing.append(token)
    return missing


def sed_expression(old: str, new: str) -> str:
    """The ``sed`` substitution that turns ``old`` into ``new`` once per line."""
    escaped = "".join("\\" + c if c in "[]\\.*^$/" else c for c in old)
    return f"s/{escaped}/{new}/"


ELISION = "[...]"


def printed_problems(
    block: Block, lines: tuple[str, ...], exit_code: int, convert: Callable[[str], str]
) -> list[str]:
    """Why the printed lines of ``block`` are not an excerpt of ``lines``, in order.

    A line ``[...]`` in a block stands for lines the page leaves out. Every other line must be one
    the run printed, in the order it printed them, and the exit status must be the run's.
    """
    problems: list[str] = []
    if block.exit_code != exit_code:
        problems.append(
            f"{block.command}: the page says exit {block.exit_code}, the run {exit_code}"
        )
    printed = [convert(line) for line in lines]
    position = 0
    for line in block.lines:
        if line == ELISION:
            continue
        try:
            position = printed.index(convert(line), position) + 1
        except ValueError:
            problems.append(f"{block.command}: the run did not print, in this order: {line!r}")
            break
    return problems


def page_problems(
    blocks: list[Block],
    runs: dict[str, tuple[int, tuple[str, ...]]],
    convert: Callable[[str], str],
) -> list[str]:
    """Compare every block of the page with the run of the same command, and every run with a block.

    ``runs`` maps a command line such as ``arena assembly inspect FILE`` to the exit status and the
    printed lines of that command.
    """
    problems: list[str] = []
    seen: list[str] = []
    for block in blocks:
        if block.command not in runs:
            problems.append(f"no run of {block.command}")
            continue
        seen.append(block.command)
        exit_code, lines = runs[block.command]
        problems += printed_problems(block, lines, exit_code, convert)
    for command in runs:
        count = seen.count(command)
        if count != 1:
            problems.append(f"{command}: the page shows it {count} times, not once")
    return problems
