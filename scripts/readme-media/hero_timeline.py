#!/usr/bin/env python3
# SPDX-License-Identifier: EUPL-1.2
"""The shared timeline of the hero clip: one file, two readers.

    hero_timeline.py tape     TIMELINE   print the vhs tape of the terminal side
    hero_timeline.py schedule TIMELINE   print the frame schedule of the viewer side as JSON
    hero_timeline.py length   TIMELINE   print the clip length in seconds
    hero_timeline.py expect   TIMELINE   print the lines the terminal text must hold
    hero_timeline.py measure  TIMELINE VIDEO   print when each result appeared in a recording
    hero_timeline.py schedule TIMELINE --results-ms A,B,C   the schedule for measured times

The timeline lists the commands typed into the terminal, the line each one prints and the pose of
the viewer tour that the printed result moves to. The tape types the commands and waits for each
result, and the schedule maps each video frame to the tour time the viewer shows, so a result that
moves in the timeline moves in both. No frame content is stored here: the viewer draws its own
frames from its recorded data.
"""

from __future__ import annotations

import json
import math
import re
import subprocess
import sys
from pathlib import Path
from typing import Any

TOUR_END_MS = 12000
MIN_FINAL_HOLD_MS = 1500
MAX_DRIFT_MS = 1500
# A command longer than the terminal is typed on several lines. Each line but the last ends in
# this, and "\n" separates the lines in the timeline file.
CONTINUATION = " \\"
# The dark tokens of web/src/theme/tokens.css, as in the other tapes.
THEME = (
    '{ "name": "tolerance-arena", "black": "#101418", "red": "#ff7a70", "green": "#a7b0ba", '
    '"yellow": "#a7b0ba", "blue": "#4cc2ff", "magenta": "#a7b0ba", "cyan": "#4cc2ff", '
    '"white": "#e6eaef", "brightBlack": "#2b333d", "brightRed": "#ff7a70", '
    '"brightGreen": "#a7b0ba", '
    '"brightYellow": "#a7b0ba", "brightBlue": "#4cc2ff", "brightMagenta": "#a7b0ba", '
    '"brightCyan": "#4cc2ff", "brightWhite": "#e6eaef", "background": "#101418", '
    '"foreground": "#e6eaef", "selection": "#2b333d", "cursor": "#e6eaef" }'
)


class TimelineError(ValueError):
    """The timeline file breaks its own rules."""


def _int(value: Any, label: str, low: int, high: int | None = None) -> int:
    if (
        isinstance(value, bool)
        or not isinstance(value, int)
        or value < low
        or (high is not None and value > high)
    ):
        bound = f"at least {low}" if high is None else f"from {low} to {high}"
        raise TimelineError(f"{label} must be a whole number {bound}, got {value!r}")
    return value


def load_timeline(path: Path) -> dict[str, Any]:
    data = json.loads(Path(path).read_text(encoding="utf-8"))
    _int(data.get("version"), "version", 1, 1)
    _int(data.get("fps"), "fps", 1, 15)
    terminal = data.get("terminal")
    if not isinstance(terminal, dict):
        raise TimelineError("terminal settings are missing")
    for key in (
        "width",
        "height",
        "padding",
        "font_size",
        "columns",
        "typing_ms",
        "typing_overhead_ms",
        "recording_lead_ms",
        "enter_delay_ms",
        "continue_ms",
        "pre_roll_ms",
        "clear_ms",
    ):
        _int(
            terminal.get(key),
            f"terminal.{key}",
            0 if key in ("pre_roll_ms", "typing_overhead_ms", "recording_lead_ms") else 1,
        )
    steps = data.get("steps")
    if not isinstance(steps, list) or not steps:
        raise TimelineError("steps must list at least one step")
    previous = 0
    for step in steps:
        for key in ("id", "command", "result"):
            if not isinstance(step.get(key), str) or not step[key]:
                raise TimelineError(f"a step needs a text {key}: {step!r}")
        lines = step["command"].split("\n")
        for position, line in enumerate(lines):
            # Every line but the last ends in a continuation, so the shell reads one command.
            if line.endswith(CONTINUATION) != (position < len(lines) - 1) or not line.strip():
                raise TimelineError(
                    f"{step['id']}: line {position + 1} of the command breaks the continuation "
                    f"rule (every line but the last ends in a space and a backslash): {line!r}"
                )
        target = _int(
            step.get("viewer_to_tour_ms"), f"{step['id']}.viewer_to_tour_ms", 0, TOUR_END_MS
        )
        if target < previous:
            raise TimelineError(
                f"{step['id']}: the viewer would go back from {previous} to {target} ms"
            )
        previous = target
        glide = _int(step.get("viewer_glide_ms"), f"{step['id']}.viewer_glide_ms", 1)
        hold = _int(step.get("hold_ms"), f"{step['id']}.hold_ms", 1)
        if hold < glide:
            raise TimelineError(
                f"{step['id']}: hold_ms {hold} is shorter than the viewer glide {glide} ms"
            )
    return data


def step_times(timeline: dict[str, Any]) -> list[dict[str, int]]:
    """When each step starts typing, when its result is on screen and when the step ends (ms)."""
    term = timeline["terminal"]
    # The recording runs recording_lead_ms before the tape types its first key (the shell start).
    now = term["recording_lead_ms"] + term["pre_roll_ms"]
    events = []
    last = len(timeline["steps"]) - 1
    for index, step in enumerate(timeline["steps"]):
        # vhs adds about typing_overhead_ms to each typed key, and the recording starts the lead
        # before the first key (both measured on vhs recordings).
        # A line break is an Enter and a short pause, not a typed key.
        keys = len(step["command"].replace("\n", ""))
        typed = keys * (term["typing_ms"] + term["typing_overhead_ms"])
        typed += step["command"].count("\n") * term["continue_ms"]
        result = now + typed + term["enter_delay_ms"]
        end = result + step["hold_ms"] + (term["clear_ms"] if index < last else 0)
        events.append({"start_ms": now, "result_ms": result, "end_ms": end})
        now = end
    return events


def total_ms(timeline: dict[str, Any]) -> int:
    """The clip length: the end of the last step, rounded up to a whole number of frames.

    A multiple of 200 ms is a whole number of frames at 15 fps (three frames), so the frame count
    follows from the length without a rounding rule.
    """
    end = step_times(timeline)[-1]["end_ms"]
    return -(-end // 200) * 200


def tape(timeline: dict[str, Any]) -> str:
    term = timeline["terminal"]
    out = [
        "# Generated from hero.timeline.json by hero_timeline.py: do not edit by hand.",
        "Require arena",
        "",
        "Output master.mp4",
        "Output master.txt",
        "",
        'Set Shell "bash"',
        f"Set Width {term['width']}",
        f"Set Height {term['height']}",
        f"Set FontSize {term['font_size']}",
        f"Set Padding {term['padding']}",
        f"Set TypingSpeed {term['typing_ms']}ms",
        f"Set Framerate {timeline['fps']}",
        "Set CursorBlink false",
        "Set WaitTimeout 180s",
        f"Set Theme {THEME}",
        "",
        f"Sleep {term['pre_roll_ms']}ms",
    ]
    last = len(timeline["steps"]) - 1
    for index, step in enumerate(timeline["steps"]):
        *continued, final = step["command"].split("\n")
        out.append("")
        for line in continued:
            out += [f'Type "{line}"', f"Sleep {term['continue_ms']}ms", "Enter"]
        out += [
            f'Type "{final}"',
            f"Sleep {term['enter_delay_ms']}ms",
            "Enter",
            "Hide",
            f"Wait+Screen /{step['result']}/",
            "Wait+Line /^\\$$/",
            "Show",
            f"Sleep {step['hold_ms']}ms",
        ]
        if index < last:
            out += ["Ctrl+L", f"Sleep {term['clear_ms']}ms"]
    return "\n".join(out) + "\n"


def results_from_bursts(times_s: list[float], steps: int, gap_s: float = 0.35) -> list[int]:
    """The time (ms) each result appeared, from the times at which the terminal picture changed.

    The picture changes in a burst when a result prints and in another when the next command clears
    the screen; the last step does not clear. A recording with another number of bursts is
    refused.
    """
    bursts: list[list[float]] = []
    for time in sorted(times_s):
        if bursts and time - bursts[-1][-1] <= gap_s:
            bursts[-1].append(time)
        else:
            bursts.append([time])
    if len(bursts) != 2 * steps - 1:
        raise TimelineError(
            f"the terminal picture changed in {len(bursts)} bursts, expected {2 * steps - 1}"
        )
    return [round(bursts[2 * index][0] * 1000) for index in range(steps)]


def _keyframes(
    timeline: dict[str, Any], results_ms: list[int] | None = None
) -> list[tuple[int, int]]:
    steps = timeline["steps"]
    if results_ms is None:
        results_ms = [event["result_ms"] for event in step_times(timeline)]
    if len(results_ms) != len(steps):
        raise TimelineError(f"expected {len(steps)} result times, got {len(results_ms)}")
    points = [(0, 0)]
    pose = 0
    for step, result in zip(steps, results_ms, strict=True):
        if result <= points[-1][0]:
            raise TimelineError(f"the result times are out of order at {result} ms")
        points.append((result, pose))
        pose = step["viewer_to_tour_ms"]
        points.append((result + step["viewer_glide_ms"], pose))
        if points[-1][0] > total_ms(timeline) - MIN_FINAL_HOLD_MS:
            raise TimelineError(
                f"no room: the viewer reaches its pose at {points[-1][0]} ms, "
                f"less than {MIN_FINAL_HOLD_MS} ms before the clip ends at {total_ms(timeline)} ms"
            )
    return points


def tour_ms(timeline: dict[str, Any], video_ms: float, results_ms: list[int] | None = None) -> int:
    """The tour time the viewer shows at a video time: still until a result prints, then a glide."""
    points = _keyframes(timeline, results_ms)
    if video_ms <= points[0][0]:
        return points[0][1]
    for (t0, p0), (t1, p1) in zip(points, points[1:], strict=False):
        if video_ms < t1:
            return round(p0 + (p1 - p0) * (video_ms - t0) / (t1 - t0))
    return points[-1][1]


def schedule(timeline: dict[str, Any], results_ms: list[int] | None = None) -> list[dict[str, int]]:
    """One row per frame. `results_ms` are the measured times the results appeared; without
    them the nominal times of the timeline apply."""
    fps = timeline["fps"]
    frames = math.ceil(total_ms(timeline) * fps / 1000)
    _keyframes(timeline, results_ms)
    return [
        {
            "frame": n,
            "video_ms": round(n * 1000 / fps),
            "tour_ms": tour_ms(timeline, n * 1000 / fps, results_ms),
        }
        for n in range(frames)
    ]


def expectations(timeline: dict[str, Any]) -> list[str]:
    return [step["result"] for step in timeline["steps"]]


def measure(timeline: dict[str, Any], video: Path) -> list[int]:
    """The times (ms) at which the results appeared in a recording of the tape, read from the video.

    A result more than MAX_DRIFT_MS from its nominal time means the shell ran at another speed.
    """
    run = subprocess.run(
        [
            "ffmpeg",
            "-v",
            "info",
            "-i",
            str(video),
            "-vf",
            "select='gt(scene,0.01)',showinfo",
            "-f",
            "null",
            "-",
        ],
        capture_output=True,
        text=True,
        check=False,
    )
    times = [float(found) for found in re.findall(r"pts_time:([0-9.]+)", run.stderr)]
    results = results_from_bursts(times, len(timeline["steps"]))
    for step, nominal, found in zip(timeline["steps"], step_times(timeline), results, strict=True):
        if abs(found - nominal["result_ms"]) > MAX_DRIFT_MS:
            raise TimelineError(
                f"{step['id']}: the result appeared at {found} ms, "
                f"the timeline says {nominal['result_ms']} ms"
            )
    return results


def main(argv: list[str]) -> int:
    if len(argv) < 3 or argv[1] not in {"tape", "schedule", "length", "expect", "measure"}:
        print(
            "usage: hero_timeline.py tape|schedule|length|expect TIMELINE [--results-ms A,B,C]",
            file=sys.stderr,
        )
        print("       hero_timeline.py measure TIMELINE VIDEO", file=sys.stderr)
        return 2
    try:
        timeline = load_timeline(Path(argv[2]))
    except (TimelineError, OSError, json.JSONDecodeError) as error:
        print(f"!! {error}", file=sys.stderr)
        return 1
    try:
        if argv[1] == "measure":
            print(",".join(str(value) for value in measure(timeline, Path(argv[3]))))
            return 0
        results = None
        if "--results-ms" in argv:
            results = [int(value) for value in argv[argv.index("--results-ms") + 1].split(",")]
        rows = schedule(timeline, results) if argv[1] == "schedule" else []
    except (TimelineError, IndexError, ValueError) as error:
        print(f"!! {error}", file=sys.stderr)
        return 1
    if argv[1] == "tape":
        sys.stdout.write(tape(timeline))
    elif argv[1] == "schedule":
        json.dump(
            {"fps": timeline["fps"], "total_ms": total_ms(timeline), "frames": rows}, sys.stdout
        )
        sys.stdout.write("\n")
    elif argv[1] == "length":
        print(f"{total_ms(timeline) / 1000:g}")
    else:
        print("\n".join(expectations(timeline)))
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
