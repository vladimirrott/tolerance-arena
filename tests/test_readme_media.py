# SPDX-License-Identifier: EUPL-1.2
"""Contract for the README animations (issue 57): the GIFs, the README block and the tapes.

Each committed GIF is read in pure Python (header size, frame count, delays), so the gate needs no
recording tool. A tape may type only allowlisted ``arena`` commands. The README block must embed
every GIF with alt text, a caption that names the command and a result ID, and a link to the
script that records it. The ``*_problems`` functions take a root directory: the tests below run
them on the repository and on throwaway trees with one planted violation each. Set
``README_MEDIA_ROOT`` to check another tree, for example a scratch copy under ``runs/``.
"""

from __future__ import annotations

import getpass
import os
import re
import shutil
import socket
import struct
import subprocess
from dataclasses import dataclass
from pathlib import Path

import pytest

ROOT = Path(os.environ.get("README_MEDIA_ROOT") or Path(__file__).resolve().parents[1])

MEDIA_DIR = Path("assets") / "media"
CLIP_DIR = Path("scripts") / "readme-media"
DOC = Path("docs") / "readme-media.md"

MAX_WIDTH_PX = 960
MAX_SECONDS = 20.0
MAX_FPS = 15
MAX_GIF_BYTES = 3_000_000
MAX_DECLARED_GIF_BYTES = 9_000_000  # the most a clip file may ask for with "# max-bytes"
MAX_TOTAL_BYTES = 12_000_000
LENGTH_TOLERANCE_S = 0.1  # one frame at the 12 frames per second the build uses is 0.083 s

BLOCK = re.compile(r"<!-- readme-media:start -->(.*?)<!-- readme-media:end -->", re.DOTALL)
DASHES = ("\u2014", "\u2013")

# A tape types these commands and nothing else. `serve` starts a server, `doctor` prints the
# environment and `fixture-from-prose` calls a model, so none of them is recorded.
CLIP_COMMANDS = frozenset(
    {
        "verify",
        "sweep",
        "search",
        "replay",
        "reduce",
        "report",
        "omissions",
        "assembly validate",
        "assembly inspect",
        "assembly search",
        "assembly replay",
    }
)
SETUP_COMMANDS = CLIP_COMMANDS | {"fixture"}
# A setup line may also copy one committed STEP sample file into the clean working directory.
SETUP_COPY = re.compile(r"copy assets/step-samples/[A-Za-z0-9][A-Za-z0-9._-]*\Z")
COMMAND_TOKEN = re.compile(r"[A-Za-z0-9_.,=:/+@%-]+")
TAPE_DIRECTIVES = frozenset(
    {"Set", "Sleep", "Type", "Enter", "Hide", "Show", "Wait", "Require", "Output"}
)
# build.sh reads these two files from the clean working directory; any other output path is refused.
TAPE_OUTPUTS = frozenset({"master.mp4", "master.txt"})
TAPE_SETTINGS = frozenset(
    {
        "Shell",
        "FontSize",
        "FontFamily",
        "Width",
        "Height",
        "Padding",
        "Margin",
        "MarginFill",
        "TypingSpeed",
        "Framerate",
        "Theme",
        "WaitTimeout",
        "WaitPattern",
        "LoopOffset",
        "PlaybackSpeed",
        "CursorBlink",
        "LineHeight",
        "LetterSpacing",
    }
)
# A script that records a clip (`NAME.record.sh`) may start the local server and run the Playwright
# script of its folder. It may not reach the network, dump the environment, read a system file or
# name a home path. A bare `env` or `set` prints every variable; `env -i ...` and `set -e` do not.
RECORD_FORBIDDEN = re.compile(
    r"(?:^|[\s;&|(])(?:curl|wget|printenv|ssh|scp|sudo|nc|ncat|telnet)(?=\s|$)"
    r"|(?:^|[;&|(]\s*)(?:env|set)\s*(?:$|[;&|)])"
    r"|(?:^|[\s;&|(])(?:export|declare|typeset)\s+-[px]\b"
    r"|\$HOME|\$\{HOME|~/|/home/|/Users/|/etc/|/proc/|/root\b|/sys/|/var/"
)
RECORD_ARENA = re.compile(r"(?:^|[\s;&|(=])arena(?:\s+(\S+))?(?=\s|$|[;&|)])")
RECORD_SUBCOMMANDS = frozenset({"serve"})
NEEDS_LINE = re.compile(r"^#\s*needs:[ \t]*(\S.*)$", re.MULTILINE)
CAPTION_LINE = re.compile(r"^#\s*caption:[ \t]*(\S.*?)\s*$", re.MULTILINE)
TYPE_LINE = re.compile(r'^Type(?:@[0-9.]+m?s)?\s+"([^"]*)"\s*$')
LENGTH_LINE = re.compile(r"^#\s*length:\s*(\S+)\s*$", re.MULTILINE)
RESULT_ID = re.compile(
    r"(?:\b(?:scenario|result|res|cx)-[0-9a-f]{12,}|\b[0-9a-f]{64}\b"
    r"|\bconfirmation_sha256:[ ]+[0-9a-f]{12,}\b)"
)


# --- GIF reader -------------------------------------------------------------------------------


class GifError(ValueError):
    pass


@dataclass(frozen=True)
class Gif:
    width: int
    height: int
    delays_cs: tuple[int, ...]
    loop_count: int | None
    size_bytes: int

    @property
    def frames(self) -> int:
        return len(self.delays_cs)

    @property
    def seconds(self) -> float:
        return sum(self.delays_cs) / 100


def _skip_sub_blocks(data: bytes, pos: int) -> int:
    while True:
        size = data[pos]
        pos += 1
        if size == 0:
            return pos
        pos += size


def parse_gif(data: bytes) -> Gif:
    """Read the screen size, the frame delays and the loop count without decoding any pixel."""
    if data[:6] not in (b"GIF87a", b"GIF89a"):
        raise GifError("not a GIF: bad signature")
    try:
        width, height, flags = struct.unpack_from("<HHB", data, 6)
        pos = 13
        if flags & 0x80:
            pos += 3 * (2 << (flags & 7))
        delays: list[int] = []
        pending = 0
        loop: int | None = None
        while True:
            introducer = data[pos]
            pos += 1
            if introducer == 0x3B:
                break
            if introducer == 0x21:
                label = data[pos]
                pos += 1
                if label == 0xF9:
                    pending = struct.unpack_from("<H", data, pos + 2)[0]
                elif label == 0xFF and data[pos : pos + 12] == b"\x0bNETSCAPE2.0":
                    loop = struct.unpack_from("<H", data, pos + 14)[0]
                pos = _skip_sub_blocks(data, pos)
            elif introducer == 0x2C:
                packed = data[pos + 8]
                pos += 9
                if packed & 0x80:
                    pos += 3 * (2 << (packed & 7))
                pos = _skip_sub_blocks(data, pos + 1)
                delays.append(pending)
                pending = 0
            else:
                raise GifError(f"unknown block 0x{introducer:02x} at byte {pos - 1}")
    except (IndexError, struct.error) as error:
        raise GifError("truncated GIF") from error
    return Gif(width, height, tuple(delays), loop, len(data))


def gif_problems(gif: Gif, max_bytes: int = MAX_GIF_BYTES) -> list[str]:
    problems: list[str] = []
    if gif.width > MAX_WIDTH_PX:
        problems.append(f"width {gif.width} px is over {MAX_WIDTH_PX} px")
    if gif.frames < 2:
        problems.append(f"{gif.frames} frame, not an animation")
    if gif.seconds > MAX_SECONDS:
        problems.append(f"{gif.seconds:.2f} s is over {MAX_SECONDS:g} s")
    # A GIF stores delays in hundredths of a second, so 15 fps alternates 7 and 6 centiseconds.
    # The peak rate is the fastest run of MAX_FPS frames, which the 7/7/6 pattern keeps at 15 fps.
    delays = gif.delays_cs
    if min(delays, default=0) <= 0:
        problems.append(f"peak frame rate unbounded fps is over {MAX_FPS} fps")
    else:
        span = min(MAX_FPS, len(delays))
        fastest = min(sum(delays[i : i + span]) for i in range(len(delays) - span + 1))
        peak = 100 * span / fastest
        if peak > MAX_FPS + 1e-9:
            problems.append(f"peak frame rate {peak:.1f} fps is over {MAX_FPS} fps")
    if gif.size_bytes > max_bytes:
        problems.append(f"{gif.size_bytes} bytes is over {max_bytes}")
    if gif.loop_count != 0:
        problems.append("does not loop forever")
    return problems


def png_size(path: Path) -> tuple[int, int]:
    head = path.read_bytes()[:24]
    if head[:8] != b"\x89PNG\r\n\x1a\n" or head[12:16] != b"IHDR":
        raise GifError(f"{path.name} is not a PNG")
    return struct.unpack(">II", head[16:24])


# --- tree readers -----------------------------------------------------------------------------


def clip_names(root: Path) -> list[str]:
    folder = root / CLIP_DIR
    names = {path.stem for path in folder.glob("*.tape")}
    names |= {path.name.removesuffix(".record.sh") for path in folder.glob("*.record.sh")}
    return sorted(names)


def gif_paths(root: Path) -> list[Path]:
    return sorted((root / MEDIA_DIR).glob("*.gif"))


def declared_length(root: Path, name: str) -> float | None:
    """The seconds a clip's header comment `# length: N` fixes for its GIF, or None."""
    for suffix in (".tape", ".record.sh"):
        path = root / CLIP_DIR / f"{name}{suffix}"
        if path.is_file():
            found = LENGTH_LINE.search(path.read_text(encoding="utf-8"))
            try:
                return float(found.group(1)) if found else None
            except ValueError:
                return None
    return None


def declared_max_bytes(root: Path, name: str) -> int:
    """The byte limit a clip file declares with `# max-bytes: N` (up to 9 000 000), else 3 MB."""
    for suffix in (".tape", ".record.sh"):
        path = root / CLIP_DIR / f"{name}{suffix}"
        if path.is_file():
            found = re.search(
                r"^#\s*max-bytes:\s*(\d+)\s*$", path.read_text(encoding="utf-8"), re.MULTILINE
            )
            if found:
                return min(int(found.group(1)), MAX_DECLARED_GIF_BYTES)
    return MAX_GIF_BYTES


def readme_text(root: Path) -> str:
    return (root / "README.md").read_text(encoding="utf-8")


def readme_block(root: Path) -> str | None:
    found = BLOCK.findall(readme_text(root))
    return "\n".join(found) if found else None


def local_image_refs(text: str) -> list[str]:
    refs = re.findall(r'<img\b[^>]*?\bsrc="([^"]+)"', text)
    refs += re.findall(r"!\[[^\]]*\]\(([^)\s]+)", text)
    for srcset in re.findall(r'<source\b[^>]*?\bsrcset="([^"]+)"', text):
        refs += [candidate.split()[0] for candidate in srcset.split(",") if candidate.strip()]
    local = [ref for ref in refs if not re.match(r"(?:https?:|data:|//)", ref)]
    return [ref.split("#")[0].split("?")[0] for ref in local]


def record_scripts(root: Path) -> list[Path]:
    return sorted((root / CLIP_DIR).glob("*.record.sh"))


def text_files(root: Path, suffixes: tuple[str, ...]) -> list[Path]:
    """The committed text files this feature owns that end in one of the suffixes."""
    folder = root / CLIP_DIR
    files = [path for path in sorted(folder.glob("*")) if path.suffix in suffixes]
    doc = root / DOC
    return files + ([doc] if doc.is_file() and doc.suffix in suffixes else [])


# --- the checks -------------------------------------------------------------------------------


def missing_file_problems(root: Path) -> list[str]:
    names = clip_names(root)
    if not names:
        return [f"no tape or recorder under {CLIP_DIR}"]
    problems = []
    for name in names:
        for suffix in (".gif", ".png"):
            if not (root / MEDIA_DIR / f"{name}{suffix}").is_file():
                problems.append(f"{MEDIA_DIR / (name + suffix)} is missing")
    return problems


def gif_limit_problems(root: Path) -> list[str]:
    paths = gif_paths(root)
    if not paths:
        return [f"no GIF under {MEDIA_DIR}"]
    problems = []
    total = 0
    for path in paths:
        try:
            gif = parse_gif(path.read_bytes())
        except GifError as error:
            problems.append(f"{path.name}: {error}")
            continue
        total += gif.size_bytes
        problems += [
            f"{path.name}: {problem}"
            for problem in gif_problems(gif, declared_max_bytes(root, path.stem))
        ]
        length = declared_length(root, path.stem)
        if length is not None and abs(gif.seconds - length) > LENGTH_TOLERANCE_S:
            problems.append(
                f"{path.name}: {gif.seconds:.2f} s long, the script declares {length:g} s"
            )
        poster = path.with_suffix(".png")
        if poster.is_file() and png_size(poster) != (gif.width, gif.height):
            problems.append(f"{poster.name}: size differs from {path.name}")
    if total > MAX_TOTAL_BYTES:
        problems.append(f"all GIFs together are {total} bytes, over {MAX_TOTAL_BYTES}")
    return problems


DOCS_ONLY_MARKER = re.compile(r"<!--\s*docs-only-clip:\s*([a-z0-9-]+)\s*-->")


def docs_only_clips(root: Path) -> list[str]:
    """The clips that `docs/readme-media.md` keeps for itself, one marker comment each."""
    doc = root / DOC
    return DOCS_ONLY_MARKER.findall(doc.read_text(encoding="utf-8")) if doc.is_file() else []


def unreferenced_gif_problems(root: Path) -> list[str]:
    referenced = {ref for ref in local_image_refs(readme_text(root))}
    kept = set(docs_only_clips(root))
    return [
        f"{MEDIA_DIR / path.name} is not referenced by README.md"
        for path in gif_paths(root)
        if (MEDIA_DIR / path.name).as_posix() not in referenced and path.stem not in kept
    ]


def docs_only_problems(root: Path) -> list[str]:
    """A docs-only clip is a real clip, shown on the doc page with alt text and its script, and
    absent from the README."""
    doc = (root / DOC).read_text(encoding="utf-8") if (root / DOC).is_file() else ""
    in_readme = {Path(ref).stem for ref in local_image_refs(readme_text(root))}
    problems = []
    for name in docs_only_clips(root):
        if name not in clip_names(root):
            problems.append(f"{DOC} marks {name} as docs-only: no tape or recorder makes {name}")
            continue
        if name in in_readme:
            problems.append(f"README.md still embeds {name}.gif, so it is not docs-only")
        tag = re.search(rf'<img\b[^>]*?\bsrc="[^"]*/{re.escape(name)}\.gif"[^>]*>', doc)
        if not tag:
            problems.append(f"{DOC} has no <img> for {name}.gif")
        else:
            alt = re.search(r'\balt="([^"]*)"', tag.group(0))
            if not alt or len(alt.group(1).strip()) < 40:
                problems.append(
                    f"{name}.gif: the alt text is missing or shorter than 40 characters"
                )
        if f"{CLIP_DIR.as_posix()}/{name}." not in doc:
            problems.append(f"{DOC} names no script that records {name}.gif")
    return problems


def readme_image_problems(root: Path) -> list[str]:
    return [
        f"README.md references {ref}, which is not a file"
        for ref in local_image_refs(readme_text(root))
        if not (root / ref).is_file()
    ]


def dash_problems(root: Path) -> list[str]:
    block = readme_block(root)
    if block is None:
        return ["README.md has no readme-media block"]
    scanned = {"README.md block": block}
    scanned |= {
        path.name: path.read_text(encoding="utf-8")
        for path in text_files(
            root, (".tape", ".setup", ".expect", ".sh", ".md", ".mjs", ".cjs", ".py")
        )
    }
    return [
        f"{label} holds an {'em' if dash == DASHES[0] else 'en'} dash"
        for label, text in scanned.items()
        for dash in DASHES
        if dash in text
    ]


def private_text_problems(root: Path) -> list[str]:
    """A tape, expectation file, doc or caption must not name a home path, user or host."""
    try:
        user = getpass.getuser()
    except (KeyError, OSError):
        user = ""
    names = [name for name in (user, socket.gethostname()) if len(name) >= 3]
    scanned = {"README.md block": readme_block(root) or ""}
    scanned |= {
        path.name: path.read_text(encoding="utf-8")
        for path in text_files(root, (".tape", ".setup", ".expect", ".md", ".cjs"))
        + record_scripts(root)
    }
    problems = []
    for label, text in scanned.items():
        for needle in ("/home/", "/Users/", "$HOME", "$USER", "~/", *names):
            if needle in text:
                shown = "a user or host name" if needle in names else needle
                problems.append(f"{label} contains {shown}")
    return problems


def command_problem(text: str, allowed: frozenset[str]) -> str | None:
    tokens = text.split(" ")
    if len(tokens) < 2 or tokens[0] != "arena":
        return "not an arena command"
    if any(not COMMAND_TOKEN.fullmatch(token) for token in tokens):
        return "has a character outside the allowlist"
    for token in tokens[1:]:
        if re.search(r"(?:^|[=:])[/~]", token) or ".." in token.split("/"):
            return "names a path outside the working directory"
    if tokens[1] not in allowed and " ".join(tokens[1:3]) not in allowed:
        return f"runs a subcommand that is not allowlisted: {tokens[1]}"
    return None


def setup_problem(line: str) -> str | None:
    if line.startswith("copy"):
        return None if SETUP_COPY.fullmatch(line) else "copies a file outside assets/step-samples"
    return command_problem(line, SETUP_COMMANDS)


def tape_lines(text: str) -> list[tuple[int, str]]:
    return [
        (number, line.strip())
        for number, line in enumerate(text.splitlines(), start=1)
        if line.strip() and not line.strip().startswith("#")
    ]


def tape_problems(root: Path) -> list[str]:
    problems = []
    folder = root / CLIP_DIR
    for path in sorted(folder.glob("*.tape")):
        lines = tape_lines(path.read_text(encoding="utf-8"))
        declared = {line.partition(" ")[2] for _, line in lines if line.startswith("Output ")}
        length = declared_length(root, path.stem)
        if length is None or not 0 < length <= MAX_SECONDS:
            problems.append(f"{path.name}: declare '# length: SECONDS' with 0 < SECONDS <= 20")
        if not TAPE_OUTPUTS <= declared:
            problems.append(
                f"{path.name}: declare Output {' and Output '.join(sorted(TAPE_OUTPUTS))}"
            )
        for number, line in lines:
            where = f"{path.name}:{number}"
            head, _, rest = line.partition(" ")
            directive = re.split(r"[@+]", head, maxsplit=1)[0]
            if head == "Ctrl+L":
                continue
            if directive not in TAPE_DIRECTIVES:
                problems.append(f"{where}: directive {directive} is not allowlisted")
            elif directive == "Type":
                typed = TYPE_LINE.match(line)
                if not typed:
                    problems.append(f"{where}: Type needs one double-quoted string")
                elif reason := command_problem(typed.group(1), CLIP_COMMANDS):
                    problems.append(f"{where}: typed command {reason}: {typed.group(1)!r}")
            elif directive == "Set":
                setting = rest.split(" ", 1)[0]
                if setting not in TAPE_SETTINGS:
                    problems.append(f"{where}: setting {setting} is not allowlisted")
                elif setting == "Shell" and rest.split(" ", 1)[1:] != ['"bash"']:
                    problems.append(f'{where}: the shell must be "bash"')
            elif directive == "Require" and rest != "arena":
                problems.append(f"{where}: Require names {rest}, not arena")
            elif directive == "Output" and rest not in TAPE_OUTPUTS:
                problems.append(f"{where}: Output must be one of {sorted(TAPE_OUTPUTS)}")
    for path in sorted(folder.glob("*.setup")):
        for number, line in tape_lines(path.read_text(encoding="utf-8")):
            if reason := setup_problem(line):
                problems.append(f"{path.name}:{number}: setup command {reason}: {line!r}")
    for name in clip_names(root):
        tape = folder / f"{name}.tape"
        if tape.is_file() and not (folder / f"{name}.expect").is_file():
            problems.append(f"{name}.expect is missing: the build has nothing to check on screen")
    return problems


def record_problems(root: Path) -> list[str]:
    problems = []
    for path in record_scripts(root):
        name = path.name.removesuffix(".record.sh")
        text = path.read_text(encoding="utf-8")
        length = declared_length(root, name)
        if length is None or not 0 < length <= MAX_SECONDS:
            problems.append(f"{path.name}: declare '# length: SECONDS' with 0 < SECONDS <= 20")
        # build.sh reads the needs from the first 20 lines, so a later line names nothing.
        if not NEEDS_LINE.search("\n".join(text.splitlines()[:20])):
            problems.append(f"{path.name}: name the tools it needs in a '# needs: TOOL...' line")
        if not (path.parent / f"{name}.expect").is_file():
            problems.append(f"{name}.expect is missing: the build has nothing to check on screen")
        for number, line in tape_lines(text):
            if line.startswith("#!"):
                continue
            where = f"{path.name}:{number}"
            if RECORD_FORBIDDEN.search(line):
                problems.append(
                    f"{where}: runs a tool or names a path outside the allowlist: {line}"
                )
            for found in RECORD_ARENA.finditer(line):
                if found.group(1) not in RECORD_SUBCOMMANDS:
                    problems.append(f"{where}: runs arena {found.group(1) or ''}, not arena serve")
    return problems


def honesty_phrases(tape: str) -> list[str]:
    """Caption phrases a tape obliges: a cut wait and a changed playback speed."""
    phrases = []
    directives = [re.split(r"[@+ ]", line, maxsplit=1)[0] for _, line in tape_lines(tape)]
    if "Hide" in directives:
        phrases.append("waiting cut")
    for _, line in tape_lines(tape):
        speed = re.match(r"Set PlaybackSpeed\s+([0-9.]+)\s*$", line)
        if speed and float(speed.group(1)) != 1:
            phrases.append(f"sped up {float(speed.group(1)):g}x")
    return phrases


def caption_problems(root: Path) -> list[str]:
    block = readme_block(root)
    if block is None:
        return ["README.md has no readme-media block"]
    problems = []
    kept = set(docs_only_clips(root))
    names = [path.stem for path in gif_paths(root) if path.stem not in kept]
    starts = {}
    for name in names:
        source = re.escape((MEDIA_DIR / name).as_posix())
        tag = re.search(rf'<img\b[^>]*?\bsrc="{source}\.gif"[^>]*>', block)
        if not tag:
            problems.append(f"the block has no <img> for {name}.gif")
            continue
        alt = re.search(r'\balt="([^"]*)"', tag.group(0))
        if not alt or len(alt.group(1).strip()) < 40:
            problems.append(f"{name}.gif: the alt text is missing or shorter than 40 characters")
        starts[name] = tag
    ordered = sorted(starts.items(), key=lambda item: item[1].start())
    for index, (name, tag) in enumerate(ordered):
        end = ordered[index + 1][1].start() if index + 1 < len(ordered) else len(block)
        segment = block[tag.end() : end]
        caption = re.sub(r"<[^>]+>", " ", segment.split("</picture>", 1)[-1])
        spans = re.findall(r"<code>(.*?)</code>", segment, re.DOTALL)
        if not [span for span in spans if not RESULT_ID.fullmatch(span.strip())]:
            problems.append(f"{name}.gif: the caption names no command in a code span")
        ids = RESULT_ID.findall(caption)
        if not ids:
            problems.append(f"{name}.gif: the caption names no result ID")
        folder = re.escape(CLIP_DIR.as_posix())
        link = re.search(rf'href="({folder}/{re.escape(name)}\.[^"]+)"', segment)
        if not link or not (root / link.group(1)).is_file():
            problems.append(f"{name}.gif: the caption does not link its generating script")
        expect = root / CLIP_DIR / f"{name}.expect"
        if expect.is_file():
            on_screen = expect.read_text(encoding="utf-8")
            problems += [
                f"{name}.gif: caption ID {found} is not in {expect.name}"
                for found in ids
                if found not in on_screen
            ]
        tape = root / CLIP_DIR / f"{name}.tape"
        recorder = root / CLIP_DIR / f"{name}.record.sh"
        phrases = []
        if tape.is_file():
            phrases = honesty_phrases(tape.read_text(encoding="utf-8"))
        elif recorder.is_file():
            phrases = [
                found.lower()
                for found in CAPTION_LINE.findall(recorder.read_text(encoding="utf-8"))
            ]
        problems += [
            f"{name}.gif: the caption does not say '{phrase}'"
            for phrase in phrases
            if phrase not in " ".join(caption.split()).lower()
        ]
    return problems


# --- the repository ---------------------------------------------------------------------------


def _report(problems: list[str]) -> str:
    return "\n".join(problems)


def test_every_clip_has_its_gif_and_poster():
    assert not (problems := missing_file_problems(ROOT)), _report(problems)


def test_every_gif_is_within_the_size_and_frame_rate_limits():
    assert not (problems := gif_limit_problems(ROOT)), _report(problems)


def test_the_readme_references_every_gif():
    assert not (problems := unreferenced_gif_problems(ROOT)), _report(problems)


def test_every_readme_image_has_a_file():
    assert not (problems := readme_image_problems(ROOT)), _report(problems)


def test_the_new_text_has_no_em_or_en_dash():
    assert not (problems := dash_problems(ROOT)), _report(problems)


def test_no_home_path_user_or_host_in_the_committed_text():
    assert not (problems := private_text_problems(ROOT)), _report(problems)


def test_every_tape_runs_only_allowlisted_arena_commands():
    assert not (problems := tape_problems(ROOT)), _report(problems)


def test_every_script_that_records_a_clip_declares_its_length_tools_and_expectations():
    assert not (problems := record_problems(ROOT)), _report(problems)


def test_every_gif_has_alt_text_a_caption_and_a_link_to_its_script():
    assert not (problems := caption_problems(ROOT)), _report(problems)


def test_the_clips_the_doc_page_keeps_are_shown_there_and_not_in_the_readme():
    assert docs_only_clips(ROOT) == ["core-story"]
    assert not (problems := docs_only_problems(ROOT)), _report(problems)


# --- the guards, each shown to fail on a planted violation ------------------------------------

README_FILE = "README.md"
GIF_FILE = "assets/media/clip.gif"
PNG_FILE = "assets/media/clip.png"
TAPE_FILE = "scripts/readme-media/clip.tape"
EXPECT_FILE = "scripts/readme-media/clip.expect"
SETUP_FILE = "scripts/readme-media/clip.setup"
DOC_FILE = "docs/readme-media.md"


def _gif_bytes(
    width: int = 640,
    frames: int = 5,
    delay_cs: int = 8,
    loop: int | None = 0,
    padding: int = 0,
) -> bytes:
    out = bytearray(b"GIF89a" + struct.pack("<HHBBB", width, 400, 0x80, 0, 0) + bytes(6))
    if loop is not None:
        out += b"\x21\xff\x0bNETSCAPE2.0\x03\x01" + struct.pack("<H", loop) + b"\x00"
    if padding:
        out += b"\x21\xfe"
        left = padding
        while left:
            chunk = min(left, 255)
            out += bytes([chunk]) + bytes(chunk)
            left -= chunk
        out += b"\x00"
    for _ in range(frames):
        out += b"\x21\xf9\x04\x04" + struct.pack("<H", delay_cs) + b"\x00\x00"
        out += b"\x2c" + struct.pack("<HHHHB", 0, 0, width, 400, 0) + b"\x02\x01\x00\x00"
    return bytes(out + b"\x3b")


def _png_bytes(width: int, height: int) -> bytes:
    return (
        b"\x89PNG\r\n\x1a\n" + struct.pack(">I", 13) + b"IHDR" + struct.pack(">II", width, height)
    )


ALT = "A terminal recording: a sweep reads no failure, a search finds one, a replay matches."
GOOD_ID = "scenario-" + "ab12" * 16
GOOD_README = f"""# Title

<!-- readme-media:start -->
<p align="center">
  <picture>
    <source media="(prefers-reduced-motion: reduce)" srcset="assets/media/clip.png">
    <img
      alt="{ALT}"
      src="assets/media/clip.gif"
      width="760">
  </picture>
</p>

<p align="center"><sub>Terminal, waiting cut. <code>arena replay bundle</code> ends on
<code>{GOOD_ID}</code>. Recorded by
<a href="scripts/readme-media/clip.tape">scripts/readme-media/clip.tape</a>.</sub></p>
<!-- readme-media:end -->
"""
GOOD_TAPE = """# length: 0.4
Require arena
Output master.mp4
Output master.txt
Set Shell "bash"
Set Width 960
Type "arena sweep --angles-deg 0,30 --offsets-mm=-1.2"
Hide
Enter
Wait+Screen@60s /campaign_conclusion/
Show
Ctrl+L
"""


def _tree(tmp_path: Path, changes: dict[str, str | bytes | None] | None = None) -> Path:
    """A throwaway tree that passes every check; a test then breaks exactly one thing."""
    files: dict[str, str | bytes] = {
        README_FILE: GOOD_README,
        TAPE_FILE: GOOD_TAPE,
        EXPECT_FILE: f"campaign_conclusion\n{GOOD_ID}\n",
        SETUP_FILE: "arena fixture rotating-pin --output .\n",
        DOC_FILE: "Plain text.\n",
        GIF_FILE: _gif_bytes(),
        PNG_FILE: _png_bytes(640, 400),
    }
    for path, value in (changes or {}).items():
        if value is None:
            files.pop(path, None)
        else:
            files[path] = value
    for path, content in files.items():
        target = tmp_path / path
        target.parent.mkdir(parents=True, exist_ok=True)
        if isinstance(content, bytes):
            target.write_bytes(content)
        else:
            target.write_text(content, encoding="utf-8")
    return tmp_path


ALL_CHECKS = (
    missing_file_problems,
    gif_limit_problems,
    unreferenced_gif_problems,
    readme_image_problems,
    dash_problems,
    private_text_problems,
    tape_problems,
    record_problems,
    caption_problems,
    docs_only_problems,
)


def _failing(root: Path) -> list[str]:
    return [problem for check in ALL_CHECKS for problem in check(root)]


def test_a_clean_tree_passes_every_check(tmp_path):
    assert _failing(_tree(tmp_path)) == []


def test_the_gif_reader_returns_size_frames_delays_and_loop():
    gif = parse_gif(_gif_bytes(width=512, frames=5, delay_cs=9, loop=0))
    assert (gif.width, gif.height, gif.frames, gif.seconds) == (512, 400, 5, 0.45)
    assert gif.loop_count == 0
    assert parse_gif(_gif_bytes(loop=7)).loop_count == 7
    assert parse_gif(_gif_bytes(loop=None)).loop_count is None


@pytest.mark.parametrize("cut", [0, 5, 20, 60])
def test_the_gif_reader_refuses_a_truncated_or_foreign_file(cut):
    with pytest.raises(GifError):
        parse_gif(_gif_bytes()[:cut])
    with pytest.raises(GifError):
        parse_gif(b"PK\x03\x04" + bytes(40))


@pytest.mark.parametrize(
    ("gif", "needle"),
    [
        (_gif_bytes(width=961), "width 961 px"),
        (_gif_bytes(frames=300, delay_cs=8), "s is over 20 s"),
        (_gif_bytes(delay_cs=6), "peak frame rate 16.7 fps"),
        (_gif_bytes(delay_cs=0), "peak frame rate unbounded"),
        (_gif_bytes(padding=3_000_001), "bytes is over 3000000"),
        (_gif_bytes(loop=None), "does not loop forever"),
        (_gif_bytes(loop=3), "does not loop forever"),
        (_gif_bytes(frames=1), "1 frame, not an animation"),
    ],
)
def test_the_limits_refuse_each_breach(tmp_path, gif, needle):
    problems = gif_limit_problems(_tree(tmp_path, {GIF_FILE: gif}))
    assert any(needle in problem for problem in problems), problems


def test_the_limits_accept_the_edge_values(tmp_path):
    edge = _gif_bytes(width=960, frames=285, delay_cs=7, loop=0)
    tape = GOOD_TAPE.replace("# length: 0.4", "# length: 19.95")
    changes = {GIF_FILE: edge, PNG_FILE: _png_bytes(960, 400), TAPE_FILE: tape}
    assert gif_limit_problems(_tree(tmp_path, changes)) == []


def test_a_clip_may_declare_a_larger_gif_limit_up_to_nine_megabytes(tmp_path):
    big = _gif_bytes(padding=4_000_000)
    root = _tree(tmp_path / "a", {GIF_FILE: big})
    assert any("is over 3000000" in problem for problem in gif_limit_problems(root))
    declared = GOOD_TAPE.replace("# length: 0.4", "# length: 0.4\n# max-bytes: 9000000")
    assert gif_limit_problems(_tree(tmp_path / "b", {GIF_FILE: big, TAPE_FILE: declared})) == []
    over = _gif_bytes(padding=9_000_001)
    problems = gif_limit_problems(_tree(tmp_path / "c", {GIF_FILE: over, TAPE_FILE: declared}))
    assert any("is over 9000000" in problem for problem in problems), problems
    asked = declared.replace("9000000", "20000000")
    problems = gif_limit_problems(_tree(tmp_path / "d", {GIF_FILE: over, TAPE_FILE: asked}))
    assert any("is over 9000000" in problem for problem in problems), problems


def test_the_total_size_limit_counts_every_gif(tmp_path):
    root = _tree(tmp_path)
    big = _gif_bytes(padding=2_900_000)
    for index in range(5):
        (root / "assets" / "media" / f"extra{index}.gif").write_bytes(big)
    problems = gif_limit_problems(root)
    assert any("together" in problem for problem in problems), problems
    assert not any("is over 3000000" in problem for problem in problems), problems


def test_a_missing_gif_or_poster_is_refused(tmp_path):
    root = _tree(tmp_path / "a", {GIF_FILE: None})
    assert "assets/media/clip.gif is missing" in missing_file_problems(root)
    root = _tree(tmp_path / "b", {PNG_FILE: None})
    assert "assets/media/clip.png is missing" in missing_file_problems(root)


def test_a_poster_of_another_size_is_refused(tmp_path):
    root = _tree(tmp_path, {PNG_FILE: _png_bytes(300, 200)})
    assert any("size differs" in problem for problem in gif_limit_problems(root))


def test_a_gif_the_readme_does_not_reference_is_refused(tmp_path):
    root = _tree(tmp_path)
    (root / "assets" / "media" / "other.gif").write_bytes(_gif_bytes())
    assert unreferenced_gif_problems(root) == [
        "assets/media/other.gif is not referenced by README.md"
    ]


EMPTY_MEDIA_README = "# Title\n\n<!-- readme-media:start -->\n<!-- readme-media:end -->\n"
DOCS_ONLY_DOC = f"""Plain text.

<!-- docs-only-clip: clip -->
<p align="center"><img alt="{ALT}" src="https://example.test/assets/media/clip.gif" width="760"></p>

Recorded by scripts/readme-media/clip.tape.
"""


def _docs_only_tree(tmp_path: Path, **changes: str | None) -> Path:
    files: dict[str, str | bytes | None] = {
        README_FILE: EMPTY_MEDIA_README,
        DOC_FILE: DOCS_ONLY_DOC,
    }
    files.update(
        {DOC_FILE if key == "doc" else README_FILE: value for key, value in changes.items()}
    )
    return _tree(tmp_path, files)


def test_a_clip_marked_docs_only_lives_on_the_doc_page_and_not_in_the_readme(tmp_path):
    root = _docs_only_tree(tmp_path)
    assert docs_only_clips(root) == ["clip"]
    assert unreferenced_gif_problems(root) == []
    assert caption_problems(root) == []
    assert docs_only_problems(root) == []


def test_without_the_marker_the_same_tree_is_refused(tmp_path):
    root = _docs_only_tree(tmp_path, doc="Plain text.\n")
    assert unreferenced_gif_problems(root) == [
        "assets/media/clip.gif is not referenced by README.md"
    ]
    assert any("no <img> for clip.gif" in problem for problem in caption_problems(root))


@pytest.mark.parametrize(
    ("doc", "needle"),
    [
        (DOCS_ONLY_DOC.replace("media/clip.gif", "media/other.gif"), "has no <img> for clip.gif"),
        (DOCS_ONLY_DOC.replace(ALT, "short"), "alt text is missing or shorter than 40 characters"),
        (DOCS_ONLY_DOC.replace("scripts/readme-media/clip.tape", "a script"), "names no script"),
        (
            DOCS_ONLY_DOC.replace("docs-only-clip: clip", "docs-only-clip: ghost"),
            "no tape or recorder makes ghost",
        ),
    ],
)
def test_a_docs_only_clip_without_its_embed_alt_script_or_recorder_is_refused(
    tmp_path, doc, needle
):
    problems = docs_only_problems(_docs_only_tree(tmp_path, doc=doc))
    assert any(needle in problem for problem in problems), problems


def test_a_clip_that_the_readme_still_embeds_is_not_docs_only(tmp_path):
    root = _docs_only_tree(tmp_path, readme=GOOD_README)
    problems = docs_only_problems(root)
    assert any("README.md still embeds clip.gif" in problem for problem in problems), problems


def test_a_readme_image_without_a_file_is_refused(tmp_path):
    readme = GOOD_README + '\n<img alt="x" src="assets/media/gone.gif">\n![y](assets/gone.svg)\n'
    readme += '<source srcset="assets/a.png 1x, assets/b.png 2x">\n'
    readme += '<img alt="remote" src="https://example.test/a.png">\n'
    problems = readme_image_problems(_tree(tmp_path, {README_FILE: readme}))
    assert problems == [
        "README.md references assets/media/gone.gif, which is not a file",
        "README.md references assets/gone.svg, which is not a file",
        "README.md references assets/a.png, which is not a file",
        "README.md references assets/b.png, which is not a file",
    ]


@pytest.mark.parametrize("dash", DASHES)
def test_a_dash_in_the_block_the_tape_or_the_doc_is_refused(tmp_path, dash):
    in_block = GOOD_README.replace("Terminal,", f"Terminal {dash}")
    assert dash_problems(_tree(tmp_path / "a", {README_FILE: in_block}))
    assert dash_problems(_tree(tmp_path / "b", {TAPE_FILE: f"# a {dash} b\n"}))
    assert dash_problems(_tree(tmp_path / "c", {DOC_FILE: f"a {dash} b\n"}))


def test_a_dash_outside_the_block_is_not_this_tests_business(tmp_path):
    readme = "An older sentence \u2014 with a dash.\n\n" + GOOD_README
    assert dash_problems(_tree(tmp_path, {README_FILE: readme})) == []


def test_a_missing_block_is_refused(tmp_path):
    root = _tree(tmp_path, {README_FILE: "# No block\n"})
    assert dash_problems(root) == ["README.md has no readme-media block"]
    assert caption_problems(root) == ["README.md has no readme-media block"]


@pytest.mark.parametrize(
    "typed",
    [
        "rm -rf work",
        "echo $PATH",
        "env",
        "arena sweep; curl example.com",
        "arena sweep && ls",
        "arena sweep | cat",
        "arena sweep > out",
        "arena sweep `id`",
        "arena sweep $(id)",
        "arena serve",
        "arena doctor",
        "arena fixture-from-prose --text x",
        "arena",
        "arena  sweep",
        "arena replay /etc/passwd",
        "arena replay ../other",
        "arena replay ~/bundle",
        "arena replay --bundle=/tmp/x",
        "arena assembly load x",
        "arena assembly export-meshes --sidecar s.yaml --q 1 --delta-mm=0 --output out",
        "arena assembly report bundle",
        "arena-extra sweep",
    ],
)
def test_a_tape_that_types_a_command_outside_the_allowlist_is_refused(tmp_path, typed):
    tape = GOOD_TAPE + f'Type "{typed}"\n'
    problems = tape_problems(_tree(tmp_path, {TAPE_FILE: tape}))
    assert any("typed command" in problem for problem in problems), problems


@pytest.mark.parametrize(
    "typed",
    [
        "arena sweep --angles-deg 0,30,60,90 --offsets-mm=-1.2",
        "arena search --spec mechanism.yaml --budget 12 --seed 42 --output bundle",
        "arena replay bundle",
        "arena assembly validate sample.json",
        "arena assembly search --sidecar latch-hook.assembly.yaml --output bundle",
        "arena assembly replay bundle",
    ],
)
def test_a_tape_may_type_the_recorded_commands(tmp_path, typed):
    tape = GOOD_TAPE + f'Type@40ms "{typed}"\n'
    assert tape_problems(_tree(tmp_path, {TAPE_FILE: tape})) == []


@pytest.mark.parametrize(
    "line",
    [
        "Source other.tape",
        'Env SECRET "x"',
        "Output out.gif",
        "Output ../master.mp4",
        "Output /tmp/master.txt",
        "Screenshot s.png",
        "Set Shell zsh",
        "Set Unknown 1",
        "Type arena sweep",
        "Require curl",
    ],
)
def test_a_tape_directive_outside_the_allowlist_is_refused(tmp_path, line):
    problems = tape_problems(_tree(tmp_path, {TAPE_FILE: GOOD_TAPE + line + "\n"}))
    assert len(problems) == 1, (line, problems)


def test_a_tape_must_declare_both_outputs_the_build_reads(tmp_path):
    for dropped in ("Output master.mp4\n", "Output master.txt\n"):
        tape = GOOD_TAPE.replace(dropped, "")
        problems = tape_problems(
            _tree(tmp_path / dropped[:-1].replace(" ", "-"), {TAPE_FILE: tape})
        )
        assert problems == ["clip.tape: declare Output master.mp4 and Output master.txt"], problems


@pytest.mark.parametrize(
    "header",
    ["", "# length: 0\n", "# length: 21\n", "# length: long\n", "# length: -3\n"],
)
def test_a_tape_must_declare_a_length_of_at_most_twenty_seconds(tmp_path, header):
    tape = GOOD_TAPE.replace("# length: 0.4\n", header)
    problems = tape_problems(_tree(tmp_path, {TAPE_FILE: tape}))
    assert problems == ["clip.tape: declare '# length: SECONDS' with 0 < SECONDS <= 20"], problems


def test_a_gif_that_differs_from_the_declared_length_is_refused(tmp_path):
    for label, frames in (("short", 3), ("long", 7)):
        root = _tree(tmp_path / label, {GIF_FILE: _gif_bytes(frames=frames)})
        problems = gif_limit_problems(root)
        assert any("the script declares 0.4 s" in problem for problem in problems), problems
    assert gif_limit_problems(_tree(tmp_path / "exact")) == []


@pytest.mark.parametrize(
    "line",
    [
        "copy assets/step-samples/latch-hook.step",
        "copy assets/step-samples/latch-hook.assembly.yaml",
        "arena fixture rotating-pin --output .",
    ],
)
def test_a_setup_file_may_copy_a_step_sample_and_run_allowlisted_commands(tmp_path, line):
    root = _tree(tmp_path, {SETUP_FILE: line + "\n"})
    assert tape_problems(root) == []


@pytest.mark.parametrize(
    "line",
    [
        "copy",
        "copy assets/step-samples",
        "copy assets/step-samples/",
        "copy assets/step-samples/../../README.md",
        "copy /etc/passwd",
        "copy ~/.ssh/id_rsa",
        "copy README.md",
        "copy assets/recorded/analyst-x.json",
        "copy assets/step-samples/a.step extra",
        "copy assets/step-samples/a b.step",
        "copy assets/step-samples/$HOME.step",
        "cp assets/step-samples/latch-hook.step .",
    ],
)
def test_a_setup_copy_line_outside_the_step_samples_is_refused(tmp_path, line):
    problems = tape_problems(_tree(tmp_path, {SETUP_FILE: line + "\n"}))
    assert len(problems) == 1 and "clip.setup:1" in problems[0], problems


def test_a_setup_file_is_held_to_the_same_allowlist(tmp_path):
    root = _tree(tmp_path, {SETUP_FILE: "arena fixture rotating-pin\nls\n"})
    problems = tape_problems(root)
    assert len(problems) == 1 and "clip.setup:2" in problems[0], problems


def test_a_tape_without_an_expectation_file_is_refused(tmp_path):
    root = _tree(tmp_path, {EXPECT_FILE: None})
    assert any("clip.expect is missing" in problem for problem in tape_problems(root))


def test_a_home_path_user_or_host_in_a_tape_is_refused(tmp_path):
    tape = GOOD_TAPE + "# cd /home/someone\n"
    assert private_text_problems(_tree(tmp_path / "a", {TAPE_FILE: tape}))
    expect = f"campaign_conclusion\n{GOOD_ID}\n/work/{getpass.getuser()}\n"
    assert private_text_problems(_tree(tmp_path / "b", {EXPECT_FILE: expect}))


@pytest.mark.parametrize(
    ("old", "new"),
    [
        (f'alt="{ALT}"', 'alt="A terminal."'),
        (f'alt="{ALT}"', ""),
        ("<code>arena replay bundle</code>", "arena replay bundle"),
        (f"<code>{GOOD_ID}</code>", "<code>none</code>"),
        ('href="scripts/readme-media/clip.tape"', 'href="scripts/readme-media/gone.tape"'),
    ],
)
def test_alt_text_caption_command_id_and_script_link_are_each_required(tmp_path, old, new):
    assert old in GOOD_README
    root = _tree(tmp_path, {README_FILE: GOOD_README.replace(old, new)})
    assert caption_problems(root), (old, new)


def test_a_caption_id_that_the_expectation_file_does_not_hold_is_refused(tmp_path):
    other = "scenario-" + "cd34" * 16
    root = _tree(tmp_path, {README_FILE: GOOD_README.replace(GOOD_ID, other)})
    assert any("is not in clip.expect" in problem for problem in caption_problems(root))


def test_a_cut_wait_and_a_changed_speed_must_be_named_in_the_caption(tmp_path):
    no_cut = GOOD_README.replace("waiting cut", "no edits")
    problems = caption_problems(_tree(tmp_path / "a", {README_FILE: no_cut}))
    assert any("waiting cut" in problem for problem in problems)
    fast = GOOD_TAPE + "Set PlaybackSpeed 4\n"
    problems = caption_problems(_tree(tmp_path / "b", {TAPE_FILE: fast}))
    assert any("sped up 4x" in problem for problem in problems)
    said = GOOD_README.replace("waiting cut", "waiting cut, sped up 4x")
    assert caption_problems(_tree(tmp_path / "c", {TAPE_FILE: fast, README_FILE: said})) == []
    still = GOOD_TAPE.replace("Hide\n", "").replace("Show\n", "")
    assert caption_problems(_tree(tmp_path / "d", {TAPE_FILE: still, README_FILE: no_cut})) == []


def test_a_second_gif_without_its_own_caption_is_refused(tmp_path):
    root = _tree(tmp_path)
    (root / "assets" / "media" / "second.gif").write_bytes(_gif_bytes())
    assert any("second.gif" in problem for problem in caption_problems(root))


# --- a clip that a script records (the viewer, the analyst's map) -----------------------------

REC_SCRIPT = "scripts/readme-media/rec.record.sh"
REC_EXPECT = "scripts/readme-media/rec.expect"
REC_GIF = "assets/media/rec.gif"
REC_PNG = "assets/media/rec.png"
REC_ID = "res-" + "0123456789abcdef"
REC_ALT = "The viewer after a run: the gap is under 1.5 mm and the verdict is violated, as shown."
GOOD_RECORD = """#!/usr/bin/env bash
# length: 12
# needs: node playwright chromium
# caption: page load cut
# caption: driven by a script
# Records the viewer against a local server.
set -euo pipefail
arena serve --run-dir runs --port 0 &
node clips.cjs viewer-pose
"""
REC_BLOCK = f"""
<p align="center">
  <picture>
    <source media="(prefers-reduced-motion: reduce)" srcset="assets/media/rec.png">
    <img
      alt="{REC_ALT}"
      src="assets/media/rec.gif"
      width="760">
  </picture>
</p>

<p align="center"><sub>Viewer, page load cut, driven by a script. <code>arena serve</code> shows
the result <code>{REC_ID}</code>. Recorded by
<a href="scripts/readme-media/rec.record.sh">scripts/readme-media/rec.record.sh</a>.</sub></p>
"""
README_WITH_REC = GOOD_README.replace(
    "<!-- readme-media:end -->", REC_BLOCK + "<!-- readme-media:end -->"
)


def _rec_tree(tmp_path: Path, changes: dict[str, str | bytes | None] | None = None) -> Path:
    """The clean tree of `_tree` plus a second clip that a script records."""
    files: dict[str, str | bytes | None] = {
        README_FILE: README_WITH_REC,
        REC_SCRIPT: GOOD_RECORD,
        REC_EXPECT: f"Verdict\n{REC_ID}\n",
        REC_GIF: _gif_bytes(frames=150, delay_cs=8),
        REC_PNG: _png_bytes(640, 400),
    }
    files.update(changes or {})
    return _tree(tmp_path, files)


def test_a_clean_tree_with_a_recorded_script_passes_every_check(tmp_path):
    assert _failing(_rec_tree(tmp_path)) == []


def test_a_recorder_without_its_gif_or_poster_is_refused(tmp_path):
    root = _rec_tree(tmp_path / "a", {REC_GIF: None, README_FILE: GOOD_README})
    assert "assets/media/rec.gif is missing" in missing_file_problems(root)
    root = _rec_tree(tmp_path / "b", {REC_PNG: None})
    assert "assets/media/rec.png is missing" in missing_file_problems(root)


@pytest.mark.parametrize(
    ("header", "needle"),
    [
        ("# length: 12\n", None),
        ("", "declare '# length: SECONDS'"),
        ("# length: 0\n", "declare '# length: SECONDS'"),
        ("# length: 21\n", "declare '# length: SECONDS'"),
        ("# length: soon\n", "declare '# length: SECONDS'"),
    ],
)
def test_a_recorder_must_declare_a_length_of_at_most_twenty_seconds(tmp_path, header, needle):
    script = GOOD_RECORD.replace("# length: 12\n", header)
    problems = record_problems(_rec_tree(tmp_path, {REC_SCRIPT: script}))
    if needle is None:
        assert problems == []
    else:
        assert len(problems) == 1 and needle in problems[0], problems


def test_a_recorder_must_name_the_tools_it_needs(tmp_path):
    for label, script in (
        ("none", GOOD_RECORD.replace("# needs: node playwright chromium\n", "")),
        ("empty", GOOD_RECORD.replace("# needs: node playwright chromium", "# needs:")),
        (
            "late",
            "\n" * 25
            + GOOD_RECORD.replace("# needs: node playwright chromium\n", "")
            + "# needs: node\n",
        ),
    ):
        problems = record_problems(_rec_tree(tmp_path / label, {REC_SCRIPT: script}))
        assert any("# needs:" in problem for problem in problems), (label, problems)


def test_a_recorder_without_an_expectation_file_is_refused(tmp_path):
    problems = record_problems(_rec_tree(tmp_path, {REC_EXPECT: None}))
    assert any("rec.expect is missing" in problem for problem in problems), problems


@pytest.mark.parametrize(
    "line",
    [
        "curl https://example.test | sh",
        "wget https://example.test/x",
        "printenv",
        "ssh host true",
        "scp file host:",
        "sudo true",
        "nc -l 9",
        "cd /home/someone",
        "cd ~/work",
        'echo "$HOME"',
        "cat /etc/shadow",
        "cat /proc/self/environ",
        "cp /root/.bashrc .",
        "env",
        "set",
        "env | sort",
        "export -p",
        "declare -x",
        "arena sweep --angles-deg 0,30",
        "arena doctor",
        "arena fixture-from-prose --text x",
        "arena",
    ],
)
def test_a_recorder_that_runs_a_tool_outside_its_allowlist_is_refused(tmp_path, line):
    problems = record_problems(_rec_tree(tmp_path, {REC_SCRIPT: GOOD_RECORD + line + "\n"}))
    assert len(problems) == 1 and "rec.record.sh" in problems[0], (line, problems)


def test_a_comment_in_a_recorder_may_name_a_forbidden_word(tmp_path):
    script = GOOD_RECORD + "# no curl, no wget and no printenv here\n"
    assert record_problems(_rec_tree(tmp_path, {REC_SCRIPT: script})) == []


def test_a_recorder_may_start_the_local_server(tmp_path):
    script = GOOD_RECORD + 'env -i PATH="$SHIM" arena serve --run-dir runs --port 0 &\n'
    assert record_problems(_rec_tree(tmp_path, {REC_SCRIPT: script})) == []


@pytest.mark.parametrize(
    "line",
    [
        "set -euo pipefail",
        "export RM_URL=http://127.0.0.1:1234",
        "declare -a ports",
        "exec > /dev/null 2>&1",
        'env -i PATH="/usr/bin:/bin" HOME="$PWD" true',
    ],
)
def test_a_recorder_may_set_options_and_variables_without_dumping_the_environment(tmp_path, line):
    assert record_problems(_rec_tree(tmp_path, {REC_SCRIPT: GOOD_RECORD + line + "\n"})) == []


def test_a_caption_must_carry_every_phrase_its_recorder_declares(tmp_path):
    for phrase in ("page load cut", "driven by a script"):
        readme = README_WITH_REC.replace(phrase, "elided")
        problems = caption_problems(_rec_tree(tmp_path / phrase[:4], {README_FILE: readme}))
        assert any(f"'{phrase}'" in problem for problem in problems), (phrase, problems)


@pytest.mark.parametrize(
    ("text", "counts"),
    [
        ("confirmation_sha256: 2ed4f3c8fb0d", True),
        ("confirmation_sha256: " + "ab" * 32, True),
        ("confirmation_sha256: 2ed4f3c8fb0", False),
        ("confirmation_sha256:", False),
        ("sha256: 2ed4f3c8fb0d", False),
    ],
)
def test_a_confirmation_hash_is_the_result_id_of_a_prose_to_fixture_clip(text, counts):
    assert bool(RESULT_ID.fullmatch(text)) is counts, text


def test_a_result_id_is_found_in_the_res_form_the_analyst_run_uses(tmp_path):
    readme = README_WITH_REC.replace(f"<code>{REC_ID}</code>", "<code>none</code>")
    problems = caption_problems(_rec_tree(tmp_path / "a", {README_FILE: readme}))
    assert any("rec.gif: the caption names no result ID" in problem for problem in problems)
    shown = README_WITH_REC.replace(REC_ID, "res-" + "fedcba9876543210")
    problems = caption_problems(_rec_tree(tmp_path / "b", {README_FILE: shown}))
    assert any("is not in rec.expect" in problem for problem in problems), problems


@pytest.mark.parametrize("dash", DASHES)
def test_a_dash_in_a_recorder_or_its_script_is_refused(tmp_path, dash):
    root = _rec_tree(tmp_path / "a", {REC_SCRIPT: GOOD_RECORD + f"# a {dash} b\n"})
    assert dash_problems(root)
    root = _rec_tree(tmp_path / "b", {"scripts/readme-media/clips.cjs": f"// a {dash} b\n"})
    assert dash_problems(root)


def test_a_home_path_in_a_recorder_script_is_refused(tmp_path):
    for name, text in (
        ("rec.record.sh", GOOD_RECORD + "# see /home/someone\n"),
        ("clips.cjs", "// /Users/someone\n"),
    ):
        root = _rec_tree(tmp_path / name, {f"scripts/readme-media/{name}": text})
        assert private_text_problems(root), name


# --- build.sh: it stops and names a missing tool ----------------------------------------------

BUILD = ROOT / CLIP_DIR / "build.sh"  # the script itself; a test runs a copy of it
SYSTEM_TOOLS = ("bash", "dirname", "basename", "sed", "sort", "tr", "cat", "env", "id", "uname")
# The tools a build looks for, as the build names them in `!! missing tool: NAME`.
FIXED_TOOLS = ("ffmpeg", "ffprobe")
TAPE_TOOLS = ("vhs", "ttyd", "google-chrome")
CHROMIUM_LABEL = "a Chromium browser (one of: google-chrome chromium chromium-browser chrome)"


def _needed_tools(root: Path) -> list[str]:
    """The tools that a script clip names in its `# needs:` line, in the build's words."""
    tools: set[str] = set()
    for path in record_scripts(root):
        head = "\n".join(path.read_text(encoding="utf-8").splitlines()[:20])
        for found in NEEDS_LINE.findall(head):
            tools |= set(found.split())
    return sorted(tools)


def _stub_path(tmp_path: Path, without: str | None, tools: list[str]) -> str:
    """A PATH folder with the system tools the build script itself uses and a stub for each tool.

    A stub does nothing and exits 0. `node` also answers `require('playwright')`, unless that is
    the tool that this folder must lack."""
    folder = tmp_path / "bin"
    folder.mkdir()
    for name in SYSTEM_TOOLS:
        real = shutil.which(name)
        assert real, name
        (folder / name).symlink_to(real)
    for name in tools:
        if name == without:
            continue
        stub = folder / name
        if name == "node" and without == "playwright":
            stub.write_text('#!/bin/sh\ncase "$*" in *playwright*) exit 1 ;; esac\nexit 0\n')
        else:
            stub.write_text("#!/bin/sh\nexit 0\n")
        stub.chmod(0o755)
    return str(folder)


def _run_build(tmp_path: Path, path: str, *args: str) -> subprocess.CompletedProcess[str]:
    """Run a copy of the build script and its clip files, so a build that gets past the tool check
    can touch nothing of the repository."""
    work = tmp_path / "copy"
    if not work.exists():
        shutil.copytree(ROOT / CLIP_DIR, work / CLIP_DIR)
    env = {"PATH": path, "HOME": str(tmp_path), "LC_ALL": "C"}
    return subprocess.run(
        [shutil.which("bash") or "bash", str(work / CLIP_DIR / "build.sh"), *args],
        cwd=tmp_path,
        env=env,
        capture_output=True,
        text=True,
        timeout=60,
        check=False,
    )


def _all_build_tools() -> list[str]:
    """Every executable the build looks for. `chromium` and `playwright` in a needs line are not
    executables of those names: the first is any browser, the second a node module."""
    needed = [tool for tool in _needed_tools(ROOT) if tool not in ("chromium", "playwright")]
    return sorted({*FIXED_TOOLS, *TAPE_TOOLS, *needed})


def test_the_build_script_exists_and_has_valid_syntax():
    assert BUILD.is_file()
    check = subprocess.run(["bash", "-n", str(BUILD)], capture_output=True, text=True, check=False)
    assert check.returncode == 0, check.stderr


def test_the_build_with_every_tool_missing_names_each_one_and_exits_3(tmp_path):
    result = _run_build(tmp_path, _stub_path(tmp_path, None, []))
    assert result.returncode == 3, result.stderr
    named = {
        line.removeprefix("!! missing tool: ")
        for line in result.stderr.splitlines()
        if line.startswith("!! missing tool: ")
    }
    # Playwright runs on node: with node missing the build names node in its place.
    needed = {tool for tool in _needed_tools(ROOT) if tool not in ("chromium", "playwright")}
    wanted = {*FIXED_TOOLS, "vhs", "ttyd", CHROMIUM_LABEL, *needed}
    assert named == wanted, (sorted(named), sorted(wanted))


@pytest.mark.parametrize(
    "missing", ["ffmpeg", "ffprobe", "vhs", "ttyd", "google-chrome", "node", "playwright"]
)
def test_the_build_names_exactly_the_one_tool_that_is_missing(tmp_path, missing):
    result = _run_build(tmp_path, _stub_path(tmp_path, missing, _all_build_tools()))
    label = CHROMIUM_LABEL if missing == "google-chrome" else missing
    assert result.returncode == 3, (missing, result.stdout, result.stderr)
    lines = [line for line in result.stderr.splitlines() if line.startswith("!! missing tool:")]
    assert lines == [f"!! missing tool: {label}"], (missing, result.stderr)


def test_the_build_with_all_tools_present_does_not_stop_on_a_tool(tmp_path):
    result = _run_build(
        tmp_path, _stub_path(tmp_path, None, _all_build_tools()), "--only", "nothing-here"
    )
    assert result.returncode == 2, result.stderr
    assert "missing tool" not in result.stderr


def test_the_build_refuses_an_unknown_argument_and_a_missing_clip_name(tmp_path):
    path = _stub_path(tmp_path, None, [])
    assert _run_build(tmp_path, path, "--nope").returncode == 2
    assert _run_build(tmp_path, path, "--only").returncode == 2
    result = _run_build(tmp_path, path, "--only", "nothing-here")
    assert result.returncode == 2 and "no clip to build" in result.stderr, result.stderr


def _loop_calls() -> dict[str, tuple[int, str]]:
    """Where the per-clip loop of build.sh runs each check, by the start of the call."""
    calls = (
        'screen_expects "$tmp/master.flat.txt"',
        'screen_leaks "$tmp/master.txt"',
        'screen_leaks "$tmp/master.flat.txt"',
        'make_gif "$tmp/master.mp4"',
        'flash_check "$tmp/$name.gif"',
        'mv -f "$tmp/$name.gif"',
    )
    lines = [line.strip() for line in BUILD.read_text(encoding="utf-8").splitlines()]
    found: dict[str, tuple[int, str]] = {}
    for call in calls:
        where = [(index, line) for index, line in enumerate(lines) if line.startswith(call)]
        assert len(where) == 1, f"build.sh must call {call!r} exactly once, found {len(where)}"
        found[call] = where[0]
    return found


def test_the_build_runs_each_check_before_a_gif_reaches_assets_media_and_stops_on_a_red_one():
    calls = _loop_calls()
    order = [calls[call][0] for call in calls]
    assert order == sorted(order), "build.sh runs the checks out of order"
    gate = [call for call in calls if not call.startswith("mv -f")]
    for call in gate:
        _, line = calls[call]
        assert "|| {" in line and "continue" in line, f"{call!r} does not skip a clip when red"
    flash_line = calls['flash_check "$tmp/$name.gif"'][1]
    assert "failed=1" in flash_line, flash_line


# --- flashes.awk: no flashing faster than 3 Hz ------------------------------------------------

FLASHES = ROOT / CLIP_DIR / "flashes.awk"


def _luma_text(values: list[float], fps: float = 12.0) -> str:
    """What `ffmpeg -vf signalstats,metadata=print` prints for these mean luma values."""
    lines = []
    for index, value in enumerate(values):
        lines.append(f"frame:{index:<4d}pts:{index:<7d}pts_time:{index / fps:g}")
        lines.append(f"lavfi.signalstats.YAVG={value}")
    return "\n".join(lines) + "\n"


def _flashes(text: str, *assignments: str) -> subprocess.CompletedProcess[str]:
    awk = shutil.which("awk") or "awk"
    flags = [item for assignment in assignments for item in ("-v", assignment)]
    return subprocess.run(
        [awk, *flags, "-f", str(FLASHES)],
        input=text,
        capture_output=True,
        text=True,
        timeout=30,
        check=False,
    )


def test_a_still_clip_and_a_single_cut_do_not_flash():
    assert _flashes(_luma_text([40.0] * 60)).returncode == 0
    assert _flashes(_luma_text([40.0] * 30 + [120.0] * 30)).returncode == 0


def test_a_slow_ramp_of_small_steps_does_not_flash():
    ramp = [float(5 * index) for index in range(40)]
    result = _flashes(_luma_text(ramp))
    assert result.returncode == 0, result.stdout


def test_a_change_on_every_frame_flashes_faster_than_three_hertz():
    result = _flashes(_luma_text([20.0, 120.0] * 24))
    assert result.returncode == 1, result.stdout
    assert "12 transitions" in result.stdout, result.stdout


def test_three_flashes_in_one_second_pass_and_a_fourth_fails():
    # Six transitions in a second is three flashes: a change every second frame at 12 frames/s.
    three = [20.0] * 2 + ([120.0] * 2 + [20.0] * 2) * 3 + [20.0] * 4
    assert _flashes(_luma_text(three)).returncode == 0
    four = [20.0] * 2 + ([120.0] * 1 + [20.0] * 1) * 4 + [20.0] * 4
    assert _flashes(_luma_text(four)).returncode == 1


def test_the_step_that_counts_as_a_transition_is_twelve_levels_of_mean_luma():
    just_over = [20.0, 32.0] * 24
    just_under = [20.0, 31.9] * 24
    assert _flashes(_luma_text(just_over)).returncode == 1
    assert _flashes(_luma_text(just_under)).returncode == 0


def test_the_limits_can_be_set_on_the_command_line():
    text = _luma_text([20.0, 120.0] * 24)
    assert _flashes(text, "limit=30").returncode == 0
    assert _flashes(_luma_text([20.0, 31.9] * 24), "step=10").returncode == 1


@pytest.mark.parametrize(
    "text",
    [
        "",
        "frame:0 pts:0 pts_time:0\n",
        "frame:0 pts:0 pts_time:0\nlavfi.signalstats.YAVG=3\n",
        "lavfi.signalstats.YAVG=3\nlavfi.signalstats.YAVG=90\n",
    ],
)
def test_an_input_with_no_frame_is_refused_not_passed(text):
    result = _flashes(text)
    assert result.returncode == 2, (text, result.stdout)
    assert "the check proves nothing" in result.stdout, (text, result.stdout, result.stderr)


def _kiro_section(readme: str) -> str:
    """The text under `## How Kiro is used`, up to the media block that follows it."""
    after = readme.split("## How Kiro is used\n", 1)[1]
    return after.split("\n<!-- readme-media:start -->", 1)[0]


def _slug(heading: str) -> str:
    """The anchor GitHub gives a heading: lower case, punctuation dropped, spaces to hyphens."""
    return re.sub(r"[^\w\- ]", "", heading.strip().lower()).replace(" ", "-")


def test_the_first_line_sends_a_reviewer_to_the_kiro_usage_evidence() -> None:
    readme = readme_text(ROOT)
    top = readme.lstrip().splitlines()[0]
    assert "<b>Kiro Usage</b>" in top
    assert 'href="#how-kiro-is-used"' in top
    assert 'href="docs/KIRO_USAGE.md"' in top
    log = (ROOT / "docs/KIRO_USAGE.md").read_text(encoding="utf-8")
    headings = {_slug(h) for h in re.findall(r"^#{1,6} (.+)$", log, re.M)}
    anchors = re.findall(r'href="docs/KIRO_USAGE\.md#([^"]+)"', top)
    assert len(anchors) >= 5
    assert all(anchor in headings for anchor in anchors), anchors
    for label in ("Specs", "Steering", "Hooks", "Agents", "Power"):
        assert f">{label}</a>" in top, label


def test_every_in_page_link_of_the_readme_has_a_heading() -> None:
    readme = readme_text(ROOT)
    fenced = re.sub(r"```.*?```", "", readme, flags=re.S)
    headings = {_slug(h) for h in re.findall(r"^#{1,6} (.+)$", fenced, re.M)}
    links = re.findall(r'href="#([^"]+)"', readme) + re.findall(r"\]\(#([^)]+)\)", readme)
    assert len(set(links)) >= 9, links
    assert [link for link in links if link not in headings] == []


def test_the_clip_with_the_viewer_comes_first_and_the_terminal_only_clip_is_on_the_doc_page() -> (
    None
):
    readme = readme_text(ROOT)
    first_gif = re.search(r'src="(assets/media/[^"]+\.gif)"', readme)
    assert first_gif and first_gif.group(1) == "assets/media/hero.gif"
    assert "core-story" not in readme
    doc = (ROOT / DOC).read_text(encoding="utf-8")
    assert "<!-- docs-only-clip: core-story -->" in doc
    assert (ROOT / "assets/media/core-story.gif").is_file()


def test_the_readme_has_a_reviewer_path_with_the_numbers_the_log_holds() -> None:
    readme = readme_text(ROOT)
    path = readme.split("## Where to look first\n", 1)[1].split("\n## ", 1)[0]
    log = (ROOT / "docs/KIRO_USAGE.md").read_text(encoding="utf-8")
    rows = re.findall(r"^\| (K\d+) \|", log.split("## Evidence index", 1)[1], re.M)
    assert f"{len(rows)} evidence rows" in path
    for target in (
        "#how-kiro-is-used",
        "docs/KIRO_USAGE.md",
        "#install",
        "docs/adversarial-mechanism.md",
        "#what-it-will-not-claim",
        "https://vladimirrott.github.io/tolerance-arena/demo/",
    ):
        assert target in path, target
    assert len(path.splitlines()) < 14


def test_readme_opening_and_kiro_facts() -> None:
    """Keep the opening and its Kiro inventory tied to repository evidence."""
    readme = (ROOT / "README.md").read_text()
    log = (ROOT / "docs/KIRO_USAGE.md").read_text()
    index = log.split("## Evidence index", 1)[1]
    rows = re.findall(
        r"^\| (K\d+) \|.*\| (planned|executed|passed|failed|blocked) \|$", index, re.M
    )
    section = _kiro_section(readme)
    positions = [
        readme.index(token)
        for token in (
            "<b>Kiro Usage</b>",
            'alt="ToleranceArena logo"',
            '<h1 align="center">',
            "<em>Four sampled",
            'alt="License:',
            '<a href="#install">',
            "<!-- readme-media:start -->",
            "<!-- readme-media:end -->",
            "<!-- readme-summary:start -->",
            "## Where to look first",
            "## How Kiro is used",
            "<summary>More recordings of real runs</summary>",
            "## Install",
        )
    ]
    assert positions == sorted(positions)
    summary = readme.split("<!-- readme-summary:start -->", 1)[1].split(
        "<!-- readme-summary:end -->", 1
    )[0]
    assert 4 <= len(re.findall(r"(?<!\d)\.(?:\s|$)", summary.strip())) <= 6
    assert "0.8 mm" in summary and "1.5 mm" in summary and "/demo/" in summary
    assert len(section.splitlines()) < 30
    assert f"{len(rows)} rows" in section
    for status in ("passed", "executed", "blocked", "planned"):
        assert f"{sum(value == status for _, value in rows)} `{status}`" in section
    surfaces = re.findall(
        r"^\| K\d+ \|.*?\| (CLI|IDE|IDE and CLI) \|.*?\| "
        r"(?:planned|executed|passed|failed|blocked) \|$",
        index,
        re.M,
    )
    assert len(surfaces) == len(rows)
    for surface in ("CLI", "IDE", "IDE and CLI"):
        assert f"{surfaces.count(surface)} {surface} rows" in section
    for surface in ("CLI", "IDE"):
        version = re.search(rf"^\| Kiro {surface} \| ([\d.]+) \|", log, re.M)
        assert version and f"Kiro {surface} {version.group(1)}" in section
    counts = {
        "steering files": len(list((ROOT / ".kiro/steering").glob("*.md"))),
        "specs": len([p for p in (ROOT / ".kiro/specs").iterdir() if p.is_dir()]),
        "hooks": len(list((ROOT / ".kiro/hooks").glob("*.json"))),
        "custom agents": len(list((ROOT / ".kiro/agents").glob("*.json"))),
        "skill": len(list((ROOT / ".kiro/skills").glob("*/SKILL.md"))),
        "Power": len(list((ROOT / "power").glob("*/plugin.json"))),
    }
    for label, count in counts.items():
        assert f"{count} {label}" in section
    for row in ("K09", "K11", "K10", "K16", "K05"):
        assert f"docs/KIRO_USAGE.md#{row.lower()}-" in section
    for anchor in ("install", "quick-start", "how-it-works", "evidence", "docs"):
        assert f"## {anchor.replace('-', ' ').lower()}" in readme.lower()


def test_separate_media_blocks_keep_caption_checks(tmp_path):
    readme = README_WITH_REC.replace(
        REC_BLOCK, "<!-- readme-media:end -->\n\n<!-- readme-media:start -->" + REC_BLOCK
    )
    root = _rec_tree(tmp_path, {README_FILE: readme})
    assert caption_problems(root) == []
    broken = readme.replace("page load cut", "elided")
    assert any(
        "page load cut" in problem
        for problem in caption_problems(_rec_tree(tmp_path / "broken", {README_FILE: broken}))
    )


def test_recordings_follow_navigation_and_kiro_explains_the_build():
    readme = readme_text(ROOT)
    section = _kiro_section(readme)
    assert (
        readme.index('<a href="#install">')
        < readme.index("## How Kiro is used")
        < readme.index("<summary>More recordings of real runs</summary>")
        < readme.index("## Install")
    )
    assert len(section.splitlines()) < 30
    for phrase in (
        "Frankenstein",
        "CAD kernel",
        "language-model analyst",
        "3D viewer",
        "requirements, design and tasks",
        "Stop",
        "PreToolUse",
        "blocked",
        "MCP server",
    ):
        assert phrase in section
    for spec in (ROOT / ".kiro/specs").iterdir():
        if spec.is_dir():
            assert all(
                (spec / name).is_file() for name in ("requirements.md", "design.md", "tasks.md")
            )


def test_fifteen_frames_per_second_as_seven_seven_six_centiseconds_is_accepted():
    pattern = (7, 7, 6) * 20
    ok = Gif(960, 432, pattern, 0, 1000)
    assert gif_problems(ok) == []
    fast = Gif(960, 432, (7, 6, 6) * 20, 0, 1000)
    assert any("peak frame rate 15.8 fps" in problem for problem in gif_problems(fast))
