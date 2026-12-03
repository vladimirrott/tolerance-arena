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
import socket
import struct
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
    }
)
SETUP_COMMANDS = CLIP_COMMANDS | {"fixture"}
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
TYPE_LINE = re.compile(r'^Type(?:@[0-9.]+m?s)?\s+"([^"]*)"\s*$')
LENGTH_LINE = re.compile(r"^#\s*length:\s*(\S+)\s*$", re.MULTILINE)
RESULT_ID = re.compile(r"(?:\b(?:scenario|result|cx)-[0-9a-f]{12,}|\b[0-9a-f]{64}\b)")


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


def gif_problems(gif: Gif) -> list[str]:
    problems: list[str] = []
    if gif.width > MAX_WIDTH_PX:
        problems.append(f"width {gif.width} px is over {MAX_WIDTH_PX} px")
    if gif.frames < 2:
        problems.append(f"{gif.frames} frame, not an animation")
    if gif.seconds > MAX_SECONDS:
        problems.append(f"{gif.seconds:.2f} s is over {MAX_SECONDS:g} s")
    shortest = min(gif.delays_cs, default=0)
    if shortest <= 0 or 100 / shortest > MAX_FPS:
        peak = "unbounded" if shortest <= 0 else f"{100 / shortest:.1f}"
        problems.append(f"peak frame rate {peak} fps is over {MAX_FPS} fps")
    if gif.size_bytes > MAX_GIF_BYTES:
        problems.append(f"{gif.size_bytes} bytes is over {MAX_GIF_BYTES}")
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


def readme_text(root: Path) -> str:
    return (root / "README.md").read_text(encoding="utf-8")


def readme_block(root: Path) -> str | None:
    found = BLOCK.search(readme_text(root))
    return found.group(1) if found else None


def local_image_refs(text: str) -> list[str]:
    refs = re.findall(r'<img\b[^>]*?\bsrc="([^"]+)"', text)
    refs += re.findall(r"!\[[^\]]*\]\(([^)\s]+)", text)
    for srcset in re.findall(r'<source\b[^>]*?\bsrcset="([^"]+)"', text):
        refs += [candidate.split()[0] for candidate in srcset.split(",") if candidate.strip()]
    local = [ref for ref in refs if not re.match(r"(?:https?:|data:|//)", ref)]
    return [ref.split("#")[0].split("?")[0] for ref in local]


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
        problems += [f"{path.name}: {problem}" for problem in gif_problems(gif)]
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


def unreferenced_gif_problems(root: Path) -> list[str]:
    referenced = {ref for ref in local_image_refs(readme_text(root))}
    return [
        f"{MEDIA_DIR / path.name} is not referenced by README.md"
        for path in gif_paths(root)
        if (MEDIA_DIR / path.name).as_posix() not in referenced
    ]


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
        for path in text_files(root, (".tape", ".setup", ".expect", ".sh", ".md", ".mjs", ".py"))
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
        for path in text_files(root, (".tape", ".setup", ".expect", ".md"))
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
            if reason := command_problem(line, SETUP_COMMANDS):
                problems.append(f"{path.name}:{number}: setup command {reason}: {line!r}")
    for name in clip_names(root):
        tape = folder / f"{name}.tape"
        if tape.is_file() and not (folder / f"{name}.expect").is_file():
            problems.append(f"{name}.expect is missing: the build has nothing to check on screen")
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
    names = [path.stem for path in gif_paths(root)]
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
        if tape.is_file():
            problems += [
                f"{name}.gif: the caption does not say '{phrase}'"
                for phrase in honesty_phrases(tape.read_text(encoding="utf-8"))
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


def test_every_gif_has_alt_text_a_caption_and_a_link_to_its_script():
    assert not (problems := caption_problems(ROOT)), _report(problems)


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
            del files[path]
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
    caption_problems,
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
