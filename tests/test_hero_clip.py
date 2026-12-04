# SPDX-License-Identifier: EUPL-1.2
"""The hero clip: one shared timeline drives the terminal tape and the viewer frame schedule.

`scripts/readme-media/hero.timeline.json` lists the typed commands, the line each one prints and
the viewer pose each printed result moves to. `hero_timeline.py` turns it into the vhs tape and into
the list of (frame, video time, tour time) the frame recorder renders. These tests read the
timeline and both products without recording anything.
"""

from __future__ import annotations

import importlib.util
import json
import math
import re
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
MEDIA = ROOT / "scripts" / "readme-media"
TIMELINE = MEDIA / "hero.timeline.json"
RECORDER = MEDIA / "hero.record.sh"
TOUR_SCRIPT = ROOT / "web" / "src" / "demo" / "tourScript.ts"
HERO_COMMANDS = {"sweep", "search", "replay"}


def _load_module():
    spec = importlib.util.spec_from_file_location("hero_timeline", MEDIA / "hero_timeline.py")
    assert spec and spec.loader, "scripts/readme-media/hero_timeline.py is missing"
    module = importlib.util.module_from_spec(spec)
    sys.modules["hero_timeline"] = module
    spec.loader.exec_module(module)
    return module


@pytest.fixture(scope="module")
def ht():
    return _load_module()


@pytest.fixture()
def timeline(ht):
    return ht.load_timeline(TIMELINE)


def _tour_constants() -> dict[str, int]:
    """The beat boundaries of the demo tour, read from its source."""
    text = TOUR_SCRIPT.read_text(encoding="utf-8")
    beats = {
        name: (int(start), int(end))
        for name, start, end in re.findall(
            r'name: "(\w+)", startMs: (\d+), endMs: (\d+|TOUR_DURATION_MS)',
            text.replace("TOUR_DURATION_MS", "12000"),
        )
    }
    return {"sweep_end": beats["sweep"][1], "gap_start": beats["gap"][0], "tour_end": 12000}


def test_the_timeline_loads_and_names_the_three_results(timeline) -> None:
    assert [step["id"] for step in timeline["steps"]] == ["sweep", "search", "replay"]
    results = [step["result"] for step in timeline["steps"]]
    assert results == [
        "campaign_conclusion: no_failure_found",
        "conclusion: failure_found",
        "replay: match",
    ]


def _one_line(command: str) -> str:
    """The command as the shell reads it: each continuation (backslash, newline) is one space."""
    return re.sub(r" \\\n\s*", " ", command)


def test_every_command_is_a_real_arena_command_with_at_most_a_head_pipe(timeline) -> None:
    for step in timeline["steps"]:
        match = re.fullmatch(
            r"arena (\w+)( [A-Za-z0-9_.,=:/+@%-]+)*( \| grep -o?E '[A-Za-z_|^(): .*+=\\-]+')?",
            _one_line(step["command"]),
        )
        assert match and match.group(1) in HERO_COMMANDS, step["command"]


def test_no_typed_line_is_wider_than_the_terminal_so_no_word_is_cut(timeline) -> None:
    term = timeline["terminal"]
    for step in timeline["steps"]:
        lines = step["command"].split("\n")
        for index, line in enumerate(lines):
            prompt = "$ " if index == 0 else "> "
            # A 760 px terminal at font size 25 holds 43 characters, so a line may use 42.
            assert len(prompt + line) <= term["columns"] - 2, (len(prompt + line), line)
            assert line.endswith(" \\") == (index < len(lines) - 1), line


def test_a_multi_line_command_is_the_same_command_as_its_one_line_form(timeline) -> None:
    for step in timeline["steps"]:
        one_line = _one_line(step["command"])
        assert "\n" not in one_line and " \\ " not in one_line, one_line


def test_the_replay_keeps_the_line_with_the_scenario_id_on_screen(timeline) -> None:
    # The README caption names that ID and the contract test needs it in hero.expect.
    replay = next(step for step in timeline["steps"] if step["id"] == "replay")
    assert "grep -E 'replay: |verdict'" in _one_line(replay["command"])
    expected = (MEDIA / "hero.expect").read_text(encoding="utf-8").split("\n")
    assert any(re.fullmatch(r"scenario-[0-9a-f]{64}", line) for line in expected)


def test_the_terminal_fits_about_44_columns(timeline) -> None:
    term = timeline["terminal"]
    # Measured in the terminal text of a recording: a column is 0.658 of the font size wide
    # (41 columns at font size 27 in a 760 px terminal with 16 px padding).
    columns = (term["width"] - 2 * term["padding"]) / (0.658 * term["font_size"])
    assert 43 <= columns <= 46, columns
    assert term["columns"] == 44


def test_the_viewer_targets_are_the_beats_of_the_demo_tour(timeline) -> None:
    tour = _tour_constants()
    targets = [step["viewer_to_tour_ms"] for step in timeline["steps"]]
    assert targets == [tour["sweep_end"], tour["gap_start"], tour["tour_end"]]


def test_each_result_prints_after_its_command_and_the_viewer_moves_then(ht, timeline) -> None:
    events = ht.step_times(timeline)
    term = timeline["terminal"]
    for step, event in zip(timeline["steps"], events, strict=True):
        typed = (
            len(step["command"].replace("\n", "")) * (term["typing_ms"] + term["typing_overhead_ms"])
            + step["command"].count("\n") * term["continue_ms"]
            + term["enter_delay_ms"]
        )
        assert event["result_ms"] - event["start_ms"] == typed
        assert event["end_ms"] >= event["result_ms"] + step["viewer_glide_ms"]
    assert events[0]["start_ms"] == term["recording_lead_ms"] + term["pre_roll_ms"]
    for before, after in zip(events, events[1:], strict=False):
        assert after["start_ms"] == before["end_ms"]


def _tape_result_times(tape: str, timeline) -> list[int]:
    """Replay the tape: the shown time at which each Show runs (the output is on screen then)."""
    typing = (
        int(re.search(r"Set TypingSpeed (\d+)ms", tape).group(1))
        + timeline["terminal"]["typing_overhead_ms"]
    )
    now = 0
    hidden = False
    times = []
    for line in tape.splitlines():
        if line.startswith("Sleep") and not hidden:
            value = re.fullmatch(r"Sleep (\d+)(ms|s)", line.strip())
            now += int(value.group(1)) * (1000 if value.group(2) == "s" else 1)
        elif line.startswith("Type "):
            now += len(re.fullmatch(r'Type "(.*)"', line).group(1)) * typing
        elif line == "Hide":
            hidden = True
        elif line == "Show":
            hidden = False
            times.append(now)
    return [t + timeline["terminal"]["recording_lead_ms"] for t in times]


def test_the_tape_and_the_viewer_schedule_agree_on_when_each_result_prints(ht, timeline) -> None:
    tape = ht.tape(timeline)
    assert _tape_result_times(tape, timeline) == [e["result_ms"] for e in ht.step_times(timeline)]


def test_the_tape_waits_for_each_expected_line_and_types_each_command(ht, timeline) -> None:
    tape = ht.tape(timeline)
    for step in timeline["steps"]:
        for line in step["command"].split("\n"):
            assert f'Type "{line}"' in tape
        assert f"Wait+Screen /{step['result']}/" in tape
    assert "Output master.mp4" in tape and "Output master.txt" in tape
    assert f"Set Width {timeline['terminal']['width']}" in tape


def test_every_typed_line_of_a_step_ends_with_enter_and_the_last_one_waits(ht, timeline) -> None:
    tape = ht.tape(timeline).splitlines()
    for step in timeline["steps"]:
        lines = step["command"].split("\n")
        first = tape.index(f'Type "{lines[0]}"')
        block = tape[first : tape.index("Hide", first)]
        assert [line for line in block if line.startswith("Type ")] == [
            f'Type "{line}"' for line in lines
        ]
        assert block.count("Enter") == len(lines), block
        # The pause before each Enter is the continue pause, and before the last one the enter delay.
        pauses = [line for line in block if line.startswith("Sleep")]
        term = timeline["terminal"]
        assert pauses == [f"Sleep {term['continue_ms']}ms"] * (len(lines) - 1) + [
            f"Sleep {term['enter_delay_ms']}ms"
        ]


def test_the_tape_declares_nothing_the_other_clips_do_not(ht, timeline) -> None:
    tape = ht.tape(timeline)
    for line in tape.splitlines():
        directive = re.split(r"[@+ ]", line, maxsplit=1)[0]
        assert directive in {
            "",
            "#",
            "Require",
            "Output",
            "Set",
            "Sleep",
            "Type",
            "Enter",
            "Hide",
            "Show",
            "Wait",
            "Ctrl",
        }, line


def test_the_schedule_starts_at_the_first_pose_and_ends_on_the_last(ht, timeline) -> None:
    rows = ht.schedule(timeline)
    assert rows[0]["tour_ms"] == 0
    assert rows[-1]["tour_ms"] == 12000
    assert [row["frame"] for row in rows] == list(range(len(rows)))


def test_the_schedule_never_goes_back_and_holds_still_until_a_result_prints(ht, timeline) -> None:
    rows = ht.schedule(timeline)
    tours = [row["tour_ms"] for row in rows]
    assert tours == sorted(tours)
    events = ht.step_times(timeline)
    for event, step in zip(events, timeline["steps"], strict=True):
        before = [row["tour_ms"] for row in rows if row["video_ms"] < event["result_ms"]]
        after = [
            row["tour_ms"]
            for row in rows
            if row["video_ms"] >= event["result_ms"] + step["viewer_glide_ms"]
        ]
        assert max(before) < step["viewer_to_tour_ms"]
        assert min(after) >= step["viewer_to_tour_ms"]


def test_the_frame_count_follows_the_duration_and_the_fps(ht, timeline) -> None:
    rows = ht.schedule(timeline)
    total = ht.total_ms(timeline)
    assert len(rows) == math.ceil(total * timeline["fps"] / 1000)
    assert rows[-1]["video_ms"] < total


def test_two_schedules_of_the_same_timeline_are_equal(ht) -> None:
    first = ht.schedule(ht.load_timeline(TIMELINE))
    second = ht.schedule(ht.load_timeline(TIMELINE))
    assert first == second


def test_the_recorder_declares_the_length_the_timeline_adds_up_to(ht, timeline) -> None:
    text = RECORDER.read_text(encoding="utf-8")
    declared = float(re.search(r"^# length:\s*(\S+)", text, re.MULTILINE).group(1))
    assert declared == pytest.approx(ht.total_ms(timeline) / 1000, abs=0.05)
    assert declared <= 20


def test_the_clip_keeps_a_still_last_second_and_a_half(ht, timeline) -> None:
    last = ht.step_times(timeline)[-1]
    assert last["end_ms"] - (last["result_ms"] + timeline["steps"][-1]["viewer_glide_ms"]) >= 1500


@pytest.mark.parametrize(
    ("edit", "message"),
    [
        (lambda t: t.pop("steps"), "steps"),
        (lambda t: t["steps"].clear(), "steps"),
        (lambda t: t["steps"][0].pop("result"), "result"),
        (lambda t: t["steps"][1].update(viewer_to_tour_ms=2000), "back"),
        (lambda t: t["steps"][0].update(viewer_to_tour_ms=13000), "12000"),
        (lambda t: t["steps"][0].update(hold_ms=100), "glide"),
        (lambda t: t.update(fps=0), "fps"),
        (lambda t: t["terminal"].pop("continue_ms"), "continue_ms"),
        (lambda t: t["steps"][0].update(command="arena sweep\n  --angles-deg 0"), "continuation"),
        (lambda t: t["steps"][0].update(command="arena sweep \\\n"), "continuation"),
    ],
)
def test_a_broken_timeline_is_refused(ht, edit, message, tmp_path: Path) -> None:
    data = json.loads(TIMELINE.read_text(encoding="utf-8"))
    edit(data)
    path = tmp_path / "t.json"
    path.write_text(json.dumps(data), encoding="utf-8")
    with pytest.raises(ht.TimelineError, match=message):
        ht.load_timeline(path)


def test_bursts_of_screen_change_give_the_time_each_result_appeared(ht) -> None:
    # Per step the screen changes in a burst when the result prints and in another when it clears;
    # the last step does not clear.
    times = [4.48, 4.52, 4.56, 7.2, 7.24, 11.8, 11.84, 15.28, 16.6, 16.64]
    assert ht.results_from_bursts(times, 3) == [4480, 11800, 16600]


@pytest.mark.parametrize("times", [[], [4.5, 7.2, 11.8, 15.3], [4.5, 7.2, 11.8, 15.3, 16.6, 19.0]])
def test_a_recording_with_another_number_of_bursts_is_refused(ht, times) -> None:
    with pytest.raises(ht.TimelineError, match="bursts"):
        ht.results_from_bursts(times, 3)


def test_the_schedule_follows_measured_result_times(ht, timeline) -> None:
    nominal = [e["result_ms"] for e in ht.step_times(timeline)]
    measured = [r + 150 for r in nominal]
    rows = ht.schedule(timeline, measured)
    first = timeline["steps"][0]
    # Still at the first pose until the measured result, moving right after it.
    assert max(r["tour_ms"] for r in rows if r["video_ms"] < measured[0]) == 0
    assert any(
        0 < r["tour_ms"] < first["viewer_to_tour_ms"]
        for r in rows
        if measured[0] <= r["video_ms"] < measured[0] + first["viewer_glide_ms"]
    )
    assert len(rows) == len(ht.schedule(timeline))
    assert rows[-1]["tour_ms"] == 12000


def test_measured_times_that_leave_no_room_for_the_viewer_are_refused(ht, timeline) -> None:
    nominal = [e["result_ms"] for e in ht.step_times(timeline)]
    with pytest.raises(ht.TimelineError, match="room"):
        ht.schedule(timeline, [nominal[0], nominal[1], ht.total_ms(timeline) - 500])
    with pytest.raises(ht.TimelineError, match="order"):
        ht.schedule(timeline, [nominal[1], nominal[0], nominal[2]])
    with pytest.raises(ht.TimelineError, match="3 result"):
        ht.schedule(timeline, nominal[:2])


# --- the built pictures -----------------------------------------------------------------------


def _module(name: str, file: str):
    spec = importlib.util.spec_from_file_location(name, file)
    assert spec and spec.loader
    module = importlib.util.module_from_spec(spec)
    sys.modules[name] = module
    spec.loader.exec_module(module)
    return module


@pytest.fixture(scope="module")
def pixels():
    return _module("hero_pixels", str(MEDIA / "hero_pixels.py"))


def _poster_regions(timeline, width: int, height: int):
    """The viewer half of the poster (right of the terminal pane, below the bar): the stage, which
    fills all of it but the caption strip at the bottom."""
    term = timeline["terminal"]
    pane = round(width * term["width"] / (term["width"] + 840))
    bar = round(height * 32 / 720)
    stage_bottom = bar + round((height - bar) * 0.88)
    return (pane, bar, width, stage_bottom), (0, bar, pane, height)


def test_the_poster_shows_the_violation_colour_in_the_viewer_and_not_in_the_terminal(
    pixels, timeline
) -> None:
    poster = ROOT / "assets" / "media" / "hero.png"
    width, height, _, _ = pixels.read_png(poster)
    viewer, terminal = _poster_regions(timeline, width, height)
    assert pixels.count_violation(poster, viewer) >= 700
    assert pixels.count_violation(poster, terminal) == 0


def test_the_pixel_counter_sees_red_and_ignores_the_orange_obstacle(pixels, tmp_path: Path) -> None:
    import struct
    import zlib

    def png(path: Path, rgb: tuple[int, int, int]) -> None:
        row = b"\x00" + bytes(rgb) * 20
        raw = row * 20

        def chunk(kind: bytes, body: bytes) -> bytes:
            return (
                struct.pack(">I", len(body))
                + kind
                + body
                + struct.pack(">I", zlib.crc32(kind + body))
            )

        data = b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", struct.pack(">IIBBBBB", 20, 20, 8, 2, 0, 0, 0))
        path.write_bytes(data + chunk(b"IDAT", zlib.compress(raw)) + chunk(b"IEND", b""))

    png(tmp_path / "red.png", (190, 60, 60))
    png(tmp_path / "orange.png", (240, 170, 120))
    png(tmp_path / "grey.png", (110, 118, 126))
    assert pixels.count_violation(tmp_path / "red.png") == 400
    assert pixels.count_violation(tmp_path / "orange.png") == 0
    assert pixels.count_violation(tmp_path / "grey.png") == 0
    assert pixels.count_violation(tmp_path / "red.png", (0, 0, 10, 10)) == 100


def test_the_built_gif_has_the_frame_count_and_duration_of_the_timeline(ht, timeline) -> None:
    readme_media = _module("readme_media_tests", str(ROOT / "tests" / "test_readme_media.py"))
    gif = readme_media.parse_gif((ROOT / "assets" / "media" / "hero.gif").read_bytes())
    total = ht.total_ms(timeline)
    assert gif.frames == math.ceil(total * timeline["fps"] / 1000)
    assert gif.seconds == pytest.approx(total / 1000, abs=0.1)
    assert gif.size_bytes <= 9_000_000
    assert (gif.width, gif.height) == (960, 432)
    assert (ROOT / "assets" / "media" / "hero.mp4").stat().st_size <= 6_000_000


def test_the_hero_expectations_hold_every_printed_result_and_the_gap(ht, timeline) -> None:
    expected = (MEDIA / "hero.expect").read_text(encoding="utf-8").split("\n")
    for needle in ("no_failure_found", "failure_found", "0.8", "replay: match"):
        assert needle in expected, needle
    for result in ht.expectations(timeline):
        assert any(result.endswith(line) or line in result for line in expected), result


def _browser_tools() -> tuple[str, str] | None:
    """A browser and the folder of the playwright module, or None when either is missing."""
    import shutil
    import subprocess

    browser = next(
        (
            shutil.which(name)
            for name in ("google-chrome", "chromium", "chromium-browser")
            if shutil.which(name)
        ),
        None,
    )
    node = shutil.which("node")
    npm = shutil.which("npm")
    if not (browser and node and npm) or not (ROOT / "web" / "node_modules").is_dir():
        return None
    root = subprocess.run(
        [npm, "root", "-g"], capture_output=True, text=True, check=False
    ).stdout.strip()
    if not root or not (Path(root) / "playwright").is_dir():
        return None
    return browser, root


@pytest.mark.skipif(
    _browser_tools() is None,
    reason="needs node, the playwright module, web/node_modules and a Chromium browser",
)
def test_the_recorder_draws_the_violation_colour_at_the_last_time_and_not_at_the_third_second(
    pixels, tmp_path: Path
) -> None:
    import os
    import shutil
    import subprocess

    browser, node_path = _browser_tools()
    npx = shutil.which("npx")
    demo = tmp_path / "demo"
    env = {**os.environ, "NODE_PATH": node_path, "CHROMIUM_PATH": browser}
    build = subprocess.run(
        [
            npx,
            "--no-install",
            "vite",
            "build",
            "--config",
            "vite.demo.config.ts",
            "--outDir",
            str(demo),
            "--emptyOutDir",
        ],
        cwd=ROOT / "web",
        env=env,
        capture_output=True,
        text=True,
        timeout=120,
        check=False,
    )
    assert build.returncode == 0, build.stdout + build.stderr
    seen = {}
    for tour_ms in (3000, 12000):
        out = tmp_path / f"t{tour_ms}"
        run = subprocess.run(
            [
                "node",
                str(MEDIA / "hero-frames.cjs"),
                "--dist",
                str(demo),
                "--only-tour-ms",
                str(tour_ms),
                "--out",
                str(out),
            ],
            env=env,
            capture_output=True,
            text=True,
            timeout=180,
            check=False,
        )
        assert run.returncode == 0, run.stdout + run.stderr
        width, height, _, _ = pixels.read_png(out / "viewer.png")
        # The stage fills the pane above the caption strip.
        seen[tour_ms] = pixels.count_violation(
            out / "viewer.png", (0, 0, width, round(height * 0.88))
        )
    assert seen[12000] >= 700, seen
    assert seen[3000] * 10 < seen[12000], seen


def test_the_clip_length_is_a_whole_number_of_frames(ht, timeline) -> None:
    frames = ht.total_ms(timeline) * timeline["fps"] / 1000
    assert frames == int(frames), frames
    assert ht.total_ms(timeline) >= ht.step_times(timeline)[-1]["end_ms"]


# --- the viewer pane: the 3D stage over a caption strip ------------------------------------------


def _layout(size: str) -> dict:
    import shutil
    import subprocess

    node = shutil.which("node")
    if node is None:
        pytest.skip("needs node")
    run = subprocess.run(
        [node, str(MEDIA / "hero-layout.cjs"), size],
        capture_output=True,
        text=True,
        check=False,
    )
    assert run.returncode == 0, run.stderr
    return json.loads(run.stdout)


def test_the_viewer_pane_is_a_tall_stage_over_a_two_line_caption_strip() -> None:
    layout = _layout("840x688")
    assert layout["stage_height"] + layout["caption_height"] == 688
    assert layout["stage_height"] >= 600
    assert layout["caption_height"] >= 2 * layout["line_height"]
    assert layout["font_size"] >= 14


def test_the_viewer_pane_scales_with_the_requested_size() -> None:
    layout = _layout("1500x1000")
    assert layout["stage_height"] + layout["caption_height"] == 1000
    assert layout["stage_height"] / 1000 > 0.85


def test_a_pane_too_short_for_the_caption_is_refused() -> None:
    import shutil
    import subprocess

    node = shutil.which("node")
    if node is None:
        pytest.skip("needs node")
    run = subprocess.run(
        [node, str(MEDIA / "hero-layout.cjs"), "840x120"],
        capture_output=True,
        text=True,
        check=False,
    )
    assert run.returncode != 0
    assert "too short" in run.stderr
