# SPDX-License-Identifier: EUPL-1.2
"""The offline checks for the 12-cell analyst matrix runner (issue 35).

The script is exercised with a stub ``.venv/bin/python`` that records its argv and never reaches a
provider. The checks pin the smoke run, the registered cell order, the key staying out of argv and
output, the missing-key stop and the replacement-limit stop. No test makes a live call.
"""

from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SCRIPT = ROOT / "scripts" / "run_analyst_matrix.sh"
KEY = "gsk-matrix-SECRET-value"
CELLS = [
    ("eval-v0", "full", "low"),
    ("eval-v0", "off-lattice", "low"),
    ("eval-v1", "full", "low"),
    ("eval-v1", "off-lattice", "low"),
    ("eval-v2", "full", "low"),
    ("eval-v2", "off-lattice", "low"),
    ("eval-v3", "full", "low"),
    ("eval-v3", "off-lattice", "low"),
    ("eval-v3", "full", "none"),
    ("eval-v3", "off-lattice", "none"),
    ("eval-v3", "full", "medium"),
    ("eval-v3", "off-lattice", "medium"),
]


def make_tree(tmp_path: Path) -> Path:
    """A scratch repository with the matrix script and a stub interpreter."""
    tree = tmp_path / "tree"
    (tree / "scripts").mkdir(parents=True)
    shutil.copy2(SCRIPT, tree / "scripts" / SCRIPT.name)
    bindir = tree / ".venv" / "bin"
    bindir.mkdir(parents=True)
    stub = bindir / "python"
    stub.write_text(
        f"#!{sys.executable}\n"
        "import json, os, sys\n"
        "log = os.environ.get('STUB_LOG')\n"
        "if log:\n"
        "    with open(log, 'a', encoding='utf-8') as handle:\n"
        "        handle.write(json.dumps(sys.argv[1:]) + '\\n')\n"
        "match = os.environ.get('STUB_FAIL_MATCH')\n"
        "if match and any(match in arg for arg in sys.argv[1:]):\n"
        "    sys.exit(int(os.environ.get('STUB_FAIL_RC', '1')))\n"
        "print('stub analyst_eval run')\n",
        encoding="utf-8",
    )
    stub.chmod(0o755)
    return tree


def run_matrix(
    tree: Path,
    tmp_path: Path,
    *,
    key: str | None = KEY,
    fail_match: str | None = None,
    fail_rc: int = 1,
) -> tuple[subprocess.CompletedProcess[str], list[list[str]]]:
    log = tmp_path / "argv.jsonl"
    env = {name: value for name, value in os.environ.items() if name != "GROQ_API_KEY"}
    env["STUB_LOG"] = str(log)
    if key is not None:
        env["GROQ_API_KEY"] = key
    if fail_match is not None:
        env["STUB_FAIL_MATCH"] = fail_match
        env["STUB_FAIL_RC"] = str(fail_rc)
    done = subprocess.run(
        ["bash", str(tree / "scripts" / "run_analyst_matrix.sh")],
        cwd=tree,
        env=env,
        text=True,
        capture_output=True,
    )
    calls = (
        [json.loads(line) for line in log.read_text(encoding="utf-8").splitlines()]
        if log.is_file()
        else []
    )
    return done, calls


def options(call: list[str]) -> dict[str, str]:
    assert call[0] == "scripts/analyst_eval.py"
    args = call[1:]
    assert len(args) % 2 == 0, args
    return dict(zip(args[::2], args[1::2], strict=True))


def test_the_smoke_run_then_the_twelve_cells_run_in_order_and_the_key_stays_out(tmp_path):
    tree = make_tree(tmp_path)
    done, calls = run_matrix(tree, tmp_path)
    assert done.returncode == 0, done.stdout + done.stderr
    assert len(calls) == 13

    smoke = options(calls[0])
    assert (smoke["--rung"], smoke["--box"], smoke["--effort"]) == ("eval-v3", "full", "low")
    assert smoke["--runs"] == "1"
    assert "smoke" in Path(smoke["--out-dir"]).name
    assert Path(smoke["--out-dir"]).parent == tree / "runs" / "eval"

    out_dirs = []
    for call, expected in zip(calls[1:], CELLS, strict=True):
        cell = options(call)
        assert (cell["--rung"], cell["--box"], cell["--effort"]) == expected
        assert cell["--runs"] == "10"
        out = Path(cell["--out-dir"])
        assert out.parent == tree / "runs" / "eval"
        out_dirs.append(out)
    assert len(set(out_dirs)) == 12

    output = done.stdout + done.stderr
    assert KEY not in output
    assert KEY not in (tmp_path / "argv.jsonl").read_text(encoding="utf-8")
    assert all(KEY not in argument for call in calls for argument in call)


def test_a_missing_key_stops_before_any_call(tmp_path):
    tree = make_tree(tmp_path)
    done, calls = run_matrix(tree, tmp_path, key=None)
    assert done.returncode == 2
    assert calls == []
    assert "GROQ_API_KEY" in done.stderr
    assert "no live call" in done.stderr


def test_a_failed_smoke_run_stops_before_any_cell(tmp_path):
    tree = make_tree(tmp_path)
    done, calls = run_matrix(tree, tmp_path, fail_match="smoke-v3-full-low", fail_rc=1)
    assert done.returncode == 1
    assert len(calls) == 1
    assert "smoke run failed" in done.stderr
    assert "no matrix cell ran" in done.stderr


def test_a_cell_that_hits_its_replacement_limit_stops_the_matrix(tmp_path):
    tree = make_tree(tmp_path)
    done, calls = run_matrix(tree, tmp_path, fail_match="cell-03", fail_rc=1)
    assert done.returncode == 1
    assert len(calls) == 4  # the smoke run and cells 1 to 3
    assert "cell 3/12" in done.stderr
    assert "replacement" in done.stderr
    assert not any("cell-04" in argument for call in calls for argument in call)
    assert KEY not in done.stdout + done.stderr


def test_a_runner_error_stops_the_matrix_with_a_message(tmp_path):
    tree = make_tree(tmp_path)
    done, calls = run_matrix(tree, tmp_path, fail_match="cell-02", fail_rc=2)
    assert done.returncode == 2
    assert len(calls) == 3  # the smoke run and cells 1 to 2
    assert "cell 2/12" in done.stderr
    assert "runner failed" in done.stderr
