#!/usr/bin/env bash
# SPDX-License-Identifier: EUPL-1.2
# Check a built mdBook site: every internal link and every asset reference in the generated HTML
# must resolve to a file (and, when it names a fragment, to an id on that page), no handlebars
# text may be left unrendered, and the share-card image must exist at its declared size.
# usage: scripts/check-mdbook-links.sh [BOOK_DIR]     (default: book)
# Exit 0 only when pages and links were checked and none is broken. Exit 2 for a setup problem.
set -uo pipefail

book_dir="${1:-book}"
case "$book_dir" in
    /*) ;;
    *) book_dir="$PWD/$book_dir" ;;
esac
root="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)" || exit 2
command -v python3 >/dev/null 2>&1 || { echo "!! python3 missing" >&2; exit 2; }

python3 - "$book_dir" "$root" <<'PY'
import html.parser
import pathlib
import re
import struct
import sys
import tomllib
import urllib.parse

book = pathlib.Path(sys.argv[1])
root = pathlib.Path(sys.argv[2])
if not (book / "index.html").is_file():
    print(f"!! mdbook-links: {book} holds no index.html: build the book first", file=sys.stderr)
    raise SystemExit(2)

try:
    config = tomllib.loads((root / "book.toml").read_text(encoding="utf-8"))
    site_url = config["output"]["html"]["site-url"]
except (OSError, KeyError, tomllib.TOMLDecodeError) as error:
    print(f"!! mdbook-links: cannot read output.html.site-url from book.toml: {error!r}", file=sys.stderr)
    raise SystemExit(2)

# The print page repeats every chapter and every id, so it is not scanned.
SKIP = {"print.html"}
NOT_CHAPTERS = {"print.html", "404.html", "toc.html", "index.html"}
EXTERNAL = re.compile(r"^(?:[a-zA-Z][a-zA-Z0-9+.-]*:|//)")


class Page(html.parser.HTMLParser):
    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.ids: set[str] = set()
        self.refs: list[tuple[str, str]] = []
        self.meta: dict[str, str] = {}

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        values = {name: value or "" for name, value in attrs}
        for key in ("id", "name"):
            if key in values and values[key]:
                self.ids.add(values[key])
        if tag == "meta" and "property" in values:
            self.meta[values["property"]] = values.get("content", "")
        if tag in {"a", "link", "area"} and "href" in values:
            self.refs.append((tag, values["href"]))
        if tag in {"img", "script", "source", "iframe", "audio", "video", "track"}:
            if "src" in values:
                self.refs.append((tag, values["src"]))
            for candidate in values.get("srcset", "").split(","):
                url = candidate.strip().split(" ")[0]
                if url:
                    self.refs.append((tag, url))


def parse(path: pathlib.Path) -> Page:
    page = Page()
    page.feed(path.read_text(encoding="utf-8", errors="replace"))
    page.close()
    return page


pages = [p for p in sorted(book.rglob("*.html")) if p.relative_to(book).as_posix() not in SKIP]
parsed: dict[pathlib.Path, Page] = {}


def page_of(path: pathlib.Path) -> Page:
    if path not in parsed:
        parsed[path] = parse(path)
    return parsed[path]


checked = 0
problems: list[str] = []

for page_path in pages:
    page = page_of(page_path)
    shown = page_path.relative_to(book).as_posix()
    for tag, ref in page.refs:
        ref = ref.strip()
        if not ref or EXTERNAL.match(ref):
            continue
        checked += 1
        raw_path, _, fragment = ref.partition("#")
        raw_path = raw_path.split("?", 1)[0]
        if raw_path.startswith("/"):
            if not raw_path.startswith(site_url):
                problems.append(f"{shown}\t<{tag}> {ref}\troot-relative link outside {site_url}")
                continue
            target = book / urllib.parse.unquote(raw_path[len(site_url):])
        elif raw_path:
            target = page_path.parent / urllib.parse.unquote(raw_path)
        else:
            target = page_path
        if target.is_dir():
            target = target / "index.html"
        try:
            target = target.resolve()
            target.relative_to(book.resolve())
        except ValueError:
            problems.append(f"{shown}\t<{tag}> {ref}\tpoints outside the book")
            continue
        if not target.is_file():
            problems.append(f"{shown}\t<{tag}> {ref}\ttarget file does not exist")
            continue
        if fragment and target.suffix == ".html" and target.name not in SKIP:
            if urllib.parse.unquote(fragment) not in page_of(target).ids:
                problems.append(f"{shown}\t<{tag}> {ref}\tno element with that id")

    text = page_path.read_text(encoding="utf-8", errors="replace")
    for match in re.finditer(r"\{\{", text):
        line = text.count("\n", 0, match.start()) + 1
        context = text[match.start() : match.start() + 40].splitlines()[0]
        problems.append(f"{shown}:{line}\tunrendered handlebars text\t{context}")
        break

# The share-card image: it must exist in the build at the declared size.
card_pages = [p for p in pages if "og:image" in page_of(p).meta]
if not card_pages:
    problems.append("no page declares an og:image card")
for page_path in card_pages[:1]:  # every page carries the same card, so one real check is enough
    meta = page_of(page_path).meta
    shown = page_path.relative_to(book).as_posix()
    url = urllib.parse.urlsplit(meta["og:image"])
    if not url.path.startswith(site_url):
        problems.append(f"{shown}\tog:image {meta['og:image']}\tpath is outside {site_url}")
        continue
    image = book / urllib.parse.unquote(url.path[len(site_url):])
    if not image.is_file():
        problems.append(f"{shown}\tog:image {meta['og:image']}\tthe built book holds no such file")
        continue
    head = image.read_bytes()[:24]
    if head[:8] != b"\x89PNG\r\n\x1a\n" or head[12:16] != b"IHDR":
        problems.append(f"{shown}\tog:image {meta['og:image']}\tnot a PNG file")
        continue
    width, height = struct.unpack(">II", head[16:24])
    declared = (meta.get("og:image:width"), meta.get("og:image:height"))
    if declared != (str(width), str(height)):
        problems.append(
            f"{shown}\tog:image is {width}x{height}\tthe page declares {declared[0]}x{declared[1]}"
        )

chapters = [p for p in pages if p.relative_to(book).as_posix() not in NOT_CHAPTERS]
if not chapters:
    print("!! mdbook-links: no chapter page was checked", file=sys.stderr)
    raise SystemExit(1)
if checked == 0:
    print("!! mdbook-links: no internal link was checked", file=sys.stderr)
    raise SystemExit(1)
if problems:
    print("!! mdbook-links: broken generated links", file=sys.stderr)
    print("\n".join(problems), file=sys.stderr)
    raise SystemExit(1)

print(f"mdbook-links: checked {checked} internal links in {len(chapters)} pages")
PY
