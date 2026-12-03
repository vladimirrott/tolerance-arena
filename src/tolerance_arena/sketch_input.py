# SPDX-License-Identifier: EUPL-1.2
"""Turn a dimensioned sketch image into the prose path (issue 24).

The image becomes text and the text takes the existing prose path unchanged. One vision request
(a plain-text transcription, no tools) reads the sketch; the transcription then goes through
:func:`tolerance_arena.prose_fixture.fixture_echo`: the same screen, the one extraction request,
quote grounding, build, measurement and echo. There is no second route to a specification and no
new supported geometry. The confirmation hash is the prose hash over the transcription, so
``arena verify-fixture --description`` accepts the transcription file unchanged.

This module holds the image intake guards, the transcription screen and the orchestration. It
imports no agent runtime and no CAD library at module load: the vision request is imported lazily
from :mod:`tolerance_arena.agents.sketch_reader`. The image is never decoded here. Its bytes are
forwarded as they are, and the pixel count comes from the header.

Text inside an image is data. The transcription is screened for instruction-like text and for
unsupported mechanisms before the extraction model sees it, exactly as prose is.
"""

from __future__ import annotations

import errno
import hashlib
import os
import stat
import unicodedata
from collections.abc import Callable
from dataclasses import dataclass, field
from pathlib import Path
from typing import Literal

from tolerance_arena import prose_fixture
from tolerance_arena.prose_fixture import Refusal

MAX_IMAGE_BYTES = 4 * 1024 * 1024
MAX_IMAGE_PIXELS = 4096 * 4096
ImageFormat = Literal["png", "jpeg"]

_PNG_SIGNATURE = b"\x89PNG\r\n\x1a\n"
_JPEG_SIGNATURE = b"\xff\xd8\xff"
# Start-of-frame markers carry the image size. 0xC4 (table), 0xC8 (reserved) and 0xCC (table)
# sit in the same range and do not.
_JPEG_FRAME_MARKERS = frozenset(range(0xC0, 0xD0)) - {0xC4, 0xC8, 0xCC}
_JPEG_STANDALONE = frozenset({0x01, 0xD8, *range(0xD0, 0xD8)})
_REFUSED_CATEGORIES = frozenset({"Cf", "Zl", "Zp", "Cs"})
_READ_CHUNK = 64 * 1024


@dataclass(frozen=True)
class SketchImage:
    """A checked image file. ``data`` holds the bytes that were hashed and will be sent."""

    name: str
    format: ImageFormat
    width: int
    height: int
    sha256: str
    data: bytes = field(repr=False)


def _bad_image(reason: str) -> Refusal:
    return Refusal("invalid_image", (reason,))


def detect_format(data: bytes) -> ImageFormat | None:
    """``png`` or ``jpeg`` from the leading magic bytes, never from a file name."""
    if data.startswith(_PNG_SIGNATURE):
        return "png"
    if data.startswith(_JPEG_SIGNATURE):
        return "jpeg"
    return None


def _png_size(data: bytes) -> tuple[int, int] | None:
    # The first chunk of a PNG is IHDR: a 4-byte length of 13, the tag, then width and height.
    if len(data) < 24 or data[8:16] != b"\x00\x00\x00\x0dIHDR":
        return None
    return int.from_bytes(data[16:20], "big"), int.from_bytes(data[20:24], "big")


def _jpeg_size(data: bytes) -> tuple[int, int] | None:
    position = 2
    while position + 1 < len(data):
        if data[position] != 0xFF:
            return None
        marker = data[position + 1]
        if marker == 0xFF:  # fill byte
            position += 1
            continue
        position += 2
        if marker in _JPEG_STANDALONE:
            continue
        if marker in (0xD9, 0xDA):  # end of image or start of scan before any frame header
            return None
        if position + 2 > len(data):
            return None
        length = int.from_bytes(data[position : position + 2], "big")
        if length < 2:
            return None
        if marker in _JPEG_FRAME_MARKERS:
            if length < 8 or position + length > len(data):
                return None
            height = int.from_bytes(data[position + 3 : position + 5], "big")
            width = int.from_bytes(data[position + 5 : position + 7], "big")
            return width, height
        position += length
    return None


def _read_regular_file(path: Path) -> bytes:
    """The bytes of a regular, stable file, or an ``invalid_image`` refusal."""
    try:
        before = os.lstat(path)
    except OSError as exc:
        raise _bad_image(f"cannot read {path.name}: {exc.strerror or 'not found'}") from exc
    if stat.S_ISLNK(before.st_mode):
        raise _bad_image(f"{path.name} is a symbolic link")
    if not stat.S_ISREG(before.st_mode):
        raise _bad_image(f"{path.name} is not a regular file")
    try:
        # NOFOLLOW closes the gap between the check above and the open. NONBLOCK keeps a pipe
        # swapped in at that moment from hanging the open.
        descriptor = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK | os.O_CLOEXEC)
    except OSError as exc:
        if exc.errno == errno.ELOOP:
            raise _bad_image(f"{path.name} is a symbolic link") from exc
        raise _bad_image(f"cannot read {path.name}: {exc.strerror}") from exc
    try:
        opened = os.fstat(descriptor)
        if not stat.S_ISREG(opened.st_mode):
            raise _bad_image(f"{path.name} is not a regular file")
        if opened.st_size == 0:
            raise _bad_image(f"{path.name} is empty")
        if opened.st_size > MAX_IMAGE_BYTES:
            raise _bad_image(f"{path.name} is over {MAX_IMAGE_BYTES} bytes")
        chunks: list[bytes] = []
        total = 0
        while total <= MAX_IMAGE_BYTES:
            chunk = os.read(descriptor, _READ_CHUNK)
            if not chunk:
                break
            chunks.append(chunk)
            total += len(chunk)
        if total != opened.st_size:
            raise _bad_image(f"{path.name} changed size while it was read")
        if os.fstat(descriptor).st_size != opened.st_size:
            raise _bad_image(f"{path.name} changed size while it was read")
    finally:
        os.close(descriptor)
    return b"".join(chunks)


def inspect_image(name: str, data: bytes) -> SketchImage:
    """Check image bytes: size, magic bytes, header size and pixel count.

    Raises ``invalid_image``.
    """
    if not data:
        raise _bad_image(f"{name} is empty")
    if len(data) > MAX_IMAGE_BYTES:
        raise _bad_image(f"{name} is over {MAX_IMAGE_BYTES} bytes")
    image_format = detect_format(data)
    if image_format is None:
        raise _bad_image(f"{name} is not a PNG or JPEG file (checked by its first bytes)")
    size = _png_size(data) if image_format == "png" else _jpeg_size(data)
    if size is None:
        raise _bad_image(f"{name}: the {image_format} header holds no readable size")
    width, height = size
    if width < 1 or height < 1:
        raise _bad_image(f"{name}: the image size {width} by {height} is not positive")
    if width * height > MAX_IMAGE_PIXELS:
        raise _bad_image(f"{name}: {width} by {height} is over {MAX_IMAGE_PIXELS} pixels")
    return SketchImage(
        name=name,
        format=image_format,
        width=width,
        height=height,
        sha256=hashlib.sha256(data).hexdigest(),
        data=data,
    )


def read_sketch(path: str | os.PathLike[str]) -> SketchImage:
    """Read and check one sketch image. Raises :class:`Refusal` with code ``invalid_image``."""
    source = Path(path)
    return inspect_image(source.name, _read_regular_file(source))


def _bad_transcription(reason: str) -> Refusal:
    return Refusal("invalid_transcription", (reason,))


def screen_transcription(text: object) -> str:
    """The transcription the prose path may see, or a :class:`Refusal`.

    It must be text, hold no control character other than a newline (and no hidden format,
    separator or surrogate character), be non-empty and fit ``MAX_DESCRIPTION_BYTES``. It then
    goes through the prose screen: instruction-like text and unsupported mechanisms are refused
    with the prose codes. The result has its edge whitespace trimmed and is otherwise exact, so
    the hashed text and the written file are the same string.
    """
    if not isinstance(text, str):
        raise _bad_transcription(f"transcription must be text, got {type(text).__name__}")
    if len(text.encode("utf-8")) > prose_fixture.MAX_DESCRIPTION_BYTES:
        raise _bad_transcription(
            f"transcription is over {prose_fixture.MAX_DESCRIPTION_BYTES} bytes"
        )
    for char in text:
        category = unicodedata.category(char)
        if (category == "Cc" and char != "\n") or category in _REFUSED_CATEGORIES:
            raise _bad_transcription(
                f"transcription holds a control or hidden character (U+{ord(char):04X})"
            )
    cleaned = text.strip()
    if not cleaned:
        raise _bad_transcription("transcription is empty")
    prose_fixture.screen_description(cleaned)
    return cleaned


TranscribeFn = Callable[[SketchImage], str]


@dataclass(frozen=True)
class SketchOutcome:
    """What one sketch run produced. ``image`` and ``transcription`` are set as far as it got."""

    image: SketchImage | None
    transcription: str | None
    result: prose_fixture.Echo | prose_fixture.Questions | Refusal


def transcribe_image(image: SketchImage, *, transcribe: TranscribeFn | None = None) -> str:
    """The raw transcription from ``transcribe`` or the one-request vision runtime."""
    if transcribe is not None:
        return transcribe(image)
    from tolerance_arena.agents.sketch_reader import transcribe_sketch

    return transcribe_sketch(image)


def sketch_echo(
    path: str | os.PathLike[str],
    *,
    transcribe: TranscribeFn | None = None,
    propose: prose_fixture.ProposeFn | None = None,
    builder: prose_fixture.BuildFn | None = None,
) -> SketchOutcome:
    """Intake, transcribe, screen, then the prose path. No clearance verification runs here."""
    try:
        image = read_sketch(path)
    except Refusal as refusal:
        return SketchOutcome(None, None, refusal)
    try:
        raw = transcribe_image(image, transcribe=transcribe)
    except Exception as exc:  # the runtime reports typed failures; keep the CLI fail-closed
        code = getattr(exc, "code", "no_transcription")
        return SketchOutcome(image, None, Refusal(str(code), (f"{type(exc).__name__}: {exc}",)))
    try:
        transcription = screen_transcription(raw)
    except Refusal as refusal:
        return SketchOutcome(image, None, refusal)
    result = prose_fixture.fixture_echo(transcription, propose=propose, builder=builder)
    return SketchOutcome(image, transcription, result)


def image_document(image: SketchImage) -> dict[str, str | int]:
    """The image facts the echo and the JSON output state: never the bytes."""
    return {
        "name": image.name,
        "format": image.format,
        "width": image.width,
        "height": image.height,
        "bytes": len(image.data),
        "sha256": image.sha256,
    }


def image_lines(image: SketchImage) -> list[str]:
    """The echo lines that name the image this run came from."""
    return [
        f"image: {prose_fixture.printable(image.name)} "
        f"({image.format}, {image.width} x {image.height}, {len(image.data)} bytes)",
        f"image_sha256: {image.sha256}",
    ]


def transcription_lines(transcription: str) -> list[str]:
    """The transcription, one indented line per line of text, as printable ASCII."""
    return [
        "transcription:",
        *(f"  {prose_fixture.printable(line)}" for line in transcription.split("\n")),
    ]


def format_sketch_echo(image: SketchImage, echo: prose_fixture.Echo) -> str:
    """The terminal echo of a sketch: the image, the transcription, then the prose table."""
    lines = [
        "ToleranceArena fixture from sketch: rotating_pin_v1",
        *image_lines(image),
        *transcription_lines(echo.description),
        *prose_fixture.echo_table_lines(echo),
    ]
    return "\n".join(lines)


def description_path(spec_path: Path) -> Path:
    """Where the transcription goes: ``<output stem>.description.txt`` beside the spec."""
    return spec_path.with_name(f"{spec_path.stem}.description.txt")
