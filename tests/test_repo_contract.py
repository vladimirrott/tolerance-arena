# SPDX-License-Identifier: EUPL-1.2
"""Repository contract: the .kiro tree and the AGENTS.md entry point must stay valid.

The rules come from the Kiro documentation read on 2026-11-27/28 (steering front matter,
spec file set, hook JSON schema) and from the contest rules: root .kiro/ must be tracked,
and the project keeps one instruction system, with no CLAUDE.md.
Validators are plain functions with their own good/bad samples, so a repository that has no
hooks yet still proves the validator rejects bad input.
"""

from __future__ import annotations

import hashlib
import json
import os
import re
import subprocess
from pathlib import Path, PurePosixPath

import pytest

ROOT = Path(__file__).resolve().parents[1]
KIRO = ROOT / ".kiro"
STEERING = KIRO / "steering"
SPECS = KIRO / "specs"
HOOKS = KIRO / "hooks"

OFFICIAL_EUPL_12_SHA256 = "6fc9e709ccbfe0d77fbffa2427a983282be2eb88e47b1cdb49f21a83b4d1e665"
REQUIRED_STEERING = (
    "product.md",
    "tech.md",
    "structure.md",
    "engineering-invariants.md",
    "development-workflow.md",
    "security-and-license.md",
)
SPEC_FILES = ("requirements.md", "design.md", "tasks.md")
FRONT_MATTER_KEYS = {"inclusion", "fileMatchPattern", "name", "description"}
INCLUSION_MODES = {"always", "fileMatch", "manual", "auto"}
SCOPED_STEERING = {
    "testing.md": '["tests/**/*", "scripts/mutation_check.py"]',
    "writing.md": '["README.md", "docs/**/*"]',
}
# Digests of the steering files as of b03ae56, except development-workflow.md, which issue 40
# rewrote on purpose (a4bce94) and is pinned to its current text (the owner label list changed on
# 2026-12-02). design.md left this map when issue 59 added its studio-look paragraph: the viewer
# issues keep extending it, and the design steering invariants test below pins the rules it keeps.
STEERING_AT_B03AE56 = {
    "development-workflow.md": "4c36be8eb5b90735e421762d932018b8e381d6e32618f698ea265e07e9aaad0e",
    "engineering-invariants.md": "dca24598f94f75442810dbdf4e82fe922acfafa84bdc37b5af07e0d47dbb897a",
    "product.md": "01f5602dea431939daaf33082945ce8d75f97739fe47c06fcfdc53912a4c4fc3",
    "security-and-license.md": "532dec15c38a5cda2384202e423ba15b1626d8615784e05b6a46f9562667735a",
    "structure.md": "d11b000cf7184c6b272f48440262625d941b2d386a0e790cb8dc6bdce43d2e93",
    "tech.md": "1b020e09bf6917dfb2fa3280351d82c5f4b0143c1d37929381bc1f9e69285409",
}
HOOK_TRIGGERS = {
    "SessionStart", "UserPromptSubmit", "PreToolUse", "PostToolUse", "PostFileCreate",
    "PostFileSave", "PostFileDelete", "PreTaskExec", "PostTaskExec", "Stop", "SubagentStop",
    "SessionEnd", "PreCompact", "PostCompact", "PermissionRequest",
}  # fmt: skip
HOOK_KEYS = {"name", "description", "trigger", "matcher", "action", "timeout", "enabled", "confirm"}
HOOK_COMMAND = re.compile(r"^bash scripts/check-[a-z-]+\.sh$")
# The stop-gate wrapper is the single exception: a Stop hook must read stdin and keep a counter,
# which the check-*.sh gates do not. The wrapper itself holds no logic; the tested Python does.
HOOK_WRAPPER_COMMAND = re.compile(r"^bash scripts/hook-[a-z-]+\.sh$")


# --- validators -------------------------------------------------------------------------------


def _unquote(value: str) -> str:
    value = value.strip()
    if len(value) >= 2 and value[0] == value[-1] and value[0] in {"'", '"'}:
        return value[1:-1].strip()
    return value


def _string_list(value: str | list[str]) -> list[str]:
    """A YAML scalar or a flat list of scalars, reduced to its non-empty values."""
    if isinstance(value, list):
        items = value
    else:
        raw = value.strip()
        if raw.startswith("[") and raw.endswith("]"):
            raw = raw[1:-1].strip()
            items = [] if not raw else raw.split(",")
        else:
            items = [raw]
    return [item for item in (_unquote(part) for part in items) if item]


def parse_front_matter(text: str) -> tuple[dict[str, str | list[str]], list[str]]:
    """Read the small flat front-matter subset the repository uses.

    Values stay strings except for a block list, which becomes a list of strings. An inline list
    stays a string so its shape can be checked separately. Structural errors say what was wrong.
    """
    if not text.startswith("---\n"):
        return {}, ["front matter must start at byte 0 with '---' and no blank line before it"]
    end = text.find("\n---\n", 4)
    if end == -1:
        return {}, ["front matter is not closed by a '---' line"]
    fields: dict[str, str | list[str]] = {}
    errors: list[str] = []
    list_key: str | None = None
    for line in text[4:end].splitlines():
        match = re.fullmatch(r"([A-Za-z]+):(?:[ \t]*(.*))?", line)
        if match and match.group(1) in FRONT_MATTER_KEYS:
            key = match.group(1)
            raw = match.group(2) or ""
            fields[key] = raw if raw else []
            list_key = key if not raw else None
            continue
        item = re.fullmatch(r"[ \t]*-[ \t]*(.*)", line)
        if item and list_key is not None and isinstance(fields[list_key], list):
            fields[list_key].append(item.group(1))
            continue
        errors.append(f"unsupported front matter line: {line!r}")
        list_key = None
    return fields, errors


def front_matter_errors(text: str) -> list[str]:
    """Per the Kiro docs read on 2026-11-27 and 28 (not yet confirmed in an installed Kiro,
    KIRO_USAGE K01), steering front matter is read only when it is the first content of the file.
    """
    fields, errors = parse_front_matter(text)
    if errors:
        return errors
    mode = fields.get("inclusion")
    if not isinstance(mode, str) or mode not in INCLUSION_MODES:
        errors.append(f"inclusion must be one of {sorted(INCLUSION_MODES)}, got {mode!r}")
    if mode == "fileMatch" and not _string_list(fields.get("fileMatchPattern", "")):
        errors.append("inclusion fileMatch needs a non-empty fileMatchPattern string or list")
    if mode == "auto":
        for key in ("name", "description"):
            value = fields.get(key)
            if not isinstance(value, str) or not _unquote(value):
                errors.append("inclusion auto needs non-empty name and description")
                break
    return errors


def skill_front_matter_errors(text: str, directory_name: str) -> list[str]:
    """A skill's name equals its directory and its description has 1 to 1 024 characters."""
    fields, errors = parse_front_matter(text)
    if errors:
        return errors
    name = fields.get("name")
    if not isinstance(name, str) or re.fullmatch(r"[a-z0-9-]{1,64}", name) is None:
        errors.append("skill name must match ^[a-z0-9-]{1,64}$")
    elif name != directory_name:
        errors.append("skill name must equal its directory name")
    description = fields.get("description")
    if not isinstance(description, str):
        errors.append("skill description must be a string")
    else:
        length = len(_unquote(description))
        if not 1 <= length <= 1024:
            errors.append("skill description must hold 1 to 1 024 characters")
    return errors


def hook_document_errors(doc: object) -> list[str]:
    """Schema from kiro.dev/docs/hooks and the CLI V3 hooks page, plus the project rule that
    a hook may only run a reviewed scripts/check-*.sh or scripts/hook-*.sh, never install,
    upload or publish."""
    if not isinstance(doc, dict) or set(doc) != {"version", "hooks"}:
        return ["hook file needs exactly the keys 'version' and 'hooks'"]
    errors: list[str] = []
    if doc["version"] != "v1":
        errors.append("version must be 'v1'")
    hooks = doc["hooks"]
    if not isinstance(hooks, list) or not hooks:
        return [*errors, "'hooks' must be a non-empty array"]
    for hook in hooks:
        if not isinstance(hook, dict) or not {"name", "trigger", "action"} <= hook.keys():
            errors.append(f"hook needs name, trigger and action: {hook!r}")
            continue
        if set(hook) - HOOK_KEYS:
            errors.append(f"unknown hook keys: {sorted(set(hook) - HOOK_KEYS)}")
        if hook["trigger"] not in HOOK_TRIGGERS:
            errors.append(f"unknown trigger {hook['trigger']!r} (PascalCase, CLI V3 names)")
        action = hook["action"]
        if not isinstance(action, dict) or action.get("type") not in {"command", "agent"}:
            errors.append("action.type must be 'command' or 'agent'")
        elif action["type"] == "command":
            command = action.get("command", "")
            allowed = HOOK_COMMAND.fullmatch(command) or HOOK_WRAPPER_COMMAND.fullmatch(command)
            if set(action) != {"type", "command"} or not allowed:
                errors.append(
                    "command hooks may only run 'bash scripts/check-*.sh' or "
                    f"'bash scripts/hook-*.sh': {action!r}"
                )
        elif set(action) != {"type", "prompt"} or not action.get("prompt"):
            errors.append("agent hooks need exactly type and a non-empty prompt")
        if "timeout" in hook and not (isinstance(hook["timeout"], int) and hook["timeout"] >= 0):
            errors.append("timeout must be a non-negative integer of seconds")
        if "enabled" in hook and not isinstance(hook["enabled"], bool):
            errors.append("enabled must be a boolean")
    return errors


def requirement_ids(text: str) -> list[str]:
    return re.findall(r"^###\s+Requirement\s+([A-Z]{2,}-\d{2})\b", text, flags=re.MULTILINE)


def spec_errors(name: str, requirements: str, design: str, tasks: str) -> list[str]:
    errors: list[str] = []
    ids = requirement_ids(requirements)
    if not ids or len(set(ids)) != len(ids):
        errors.append(f"{name}: requirements need unique '### Requirement XX-NN' headings")
    blocks = re.split(r"^###\s+Requirement\s", requirements, flags=re.MULTILINE)[1:]
    for block in blocks:
        head = block.splitlines()[0]
        if not re.search(r"^\s*\d+\.\s+(WHEN|IF|WHILE|WHERE)\s.+\bSHALL\b", block, flags=re.M):
            errors.append(f"{name}: requirement {head!r} has no EARS 'WHEN ... SHALL ...' line")
    for rid in ids:
        if rid not in design:
            errors.append(f"{name}: design.md never mentions {rid}")
    task_blocks = re.split(r"^(?=- \[[ xX]\]\*? )", tasks, flags=re.MULTILINE)[1:]
    if not task_blocks:
        errors.append(f"{name}: tasks.md has no '- [ ]' task")
    for block in task_blocks:
        title = block.splitlines()[0]
        refs = re.findall(r"_Requirements:\s*([^_\n]+)_", block)
        listed = [r.strip() for chunk in refs for r in chunk.split(",")]
        if not listed:
            errors.append(f"{name}: task {title!r} has no '_Requirements: ..._' line")
        for ref in listed:
            if ref not in ids:
                errors.append(f"{name}: task {title!r} cites unknown requirement {ref!r}")
        if re.match(r"- \[[xX]\]", block) and not re.search(r"^\s+Evidence:", block, flags=re.M):
            errors.append(f"{name}: completed task {title!r} has no 'Evidence:' line")
    return errors


def git_check_ignore(path: str) -> int:
    """0 = ignored, 1 = not ignored. The environment is scrubbed of GIT_* variables so a
    pre-commit hook cannot point this call at a different repository."""
    env = {k: v for k, v in os.environ.items() if not k.startswith("GIT_")}
    done = subprocess.run(
        ["git", "-C", str(ROOT), "check-ignore", "-q", "--no-index", path],
        env=env, capture_output=True, text=True, timeout=30, check=False,
    )  # fmt: skip
    assert done.returncode in (0, 1), f"git check-ignore failed: {done.stderr}"
    return done.returncode


def test_env_example_is_tracked_and_holds_no_key_while_real_env_files_stay_ignored():
    assert git_check_ignore(".env") == 0, "positive control: a real .env file must be ignored"
    assert git_check_ignore(".env.example") == 1, "the example must not be hidden by .env.*"
    lines = (ROOT / ".env.example").read_text().splitlines()
    assert "GROQ_API_KEY=" in lines, "the key line must exist and stay empty"
    assert not any(re.match(r"GROQ_API_KEY=\S", line) for line in lines)


# --- the validators must bite -----------------------------------------------------------------


def test_front_matter_validator_rejects_bad_files():
    good = "---\ninclusion: always\n---\n# Title\n"
    assert front_matter_errors(good) == []
    assert front_matter_errors("\n" + good)  # blank line before the block
    assert front_matter_errors("# no front matter\n")
    assert front_matter_errors("---\ninclusion: sometimes\n---\n")
    assert front_matter_errors("---\ninclusions: always\n---\n")  # typo in the key
    assert front_matter_errors("---\ninclusion: fileMatch\n---\n")  # pattern missing
    assert front_matter_errors("---\ninclusion: auto\nname: x\n---\n")  # description missing
    assert front_matter_errors("---\ninclusion: always\n")  # not closed


@pytest.mark.parametrize(
    "pattern",
    [
        "tests/**/*",
        '"tests/**/*"',
        "'tests/**/*'",
        '["tests/**/*"]',
        '["tests/**/*", "scripts/mutation_check.py"]',
        "['tests/**/*', 'scripts/mutation_check.py']",
    ],
)
def test_front_matter_accepts_a_non_empty_file_match_string_or_list(pattern):
    text = f"---\ninclusion: fileMatch\nfileMatchPattern: {pattern}\n---\n"
    assert front_matter_errors(text) == []


def test_front_matter_accepts_a_yaml_list_of_file_match_patterns():
    text = (
        "---\ninclusion: fileMatch\nfileMatchPattern:\n"
        '  - "tests/**/*"\n  - "scripts/mutation_check.py"\n---\n'
    )
    assert front_matter_errors(text) == []


@pytest.mark.parametrize("pattern", ['""', "''", "[]", '[""]', "[ ]"])
def test_front_matter_rejects_an_empty_file_match_string_or_list(pattern):
    text = f"---\ninclusion: fileMatch\nfileMatchPattern: {pattern}\n---\n"
    assert front_matter_errors(text)


def test_front_matter_rejects_an_empty_file_match_value():
    assert front_matter_errors("---\ninclusion: fileMatch\nfileMatchPattern:\n---\n")


def test_parse_front_matter_reports_a_missing_opening_delimiter_at_byte_zero():
    good = "---\ninclusion: always\n---\n"
    assert parse_front_matter("\n" + good) == (
        {},
        ["front matter must start at byte 0 with '---' and no blank line before it"],
    )


def test_parse_front_matter_reports_a_missing_closing_delimiter():
    assert parse_front_matter("---\ninclusion: always\n") == (
        {},
        ["front matter is not closed by a '---' line"],
    )


def test_front_matter_requires_an_inclusion_mode():
    assert front_matter_errors("---\nname: example\n---\n")


def test_front_matter_rejects_an_unknown_key_even_with_a_valid_mode():
    assert front_matter_errors("---\ninclusion: always\nsurprise: value\n---\n")


def test_front_matter_auto_requires_non_empty_name_and_description():
    good = "---\ninclusion: auto\nname: verify\ndescription: Before reporting a result\n---\n"
    assert front_matter_errors(good) == []
    assert front_matter_errors(good.replace("name: verify", 'name: ""'))
    assert front_matter_errors(
        good.replace("description: Before reporting a result", 'description: ""')
    )


def test_hook_validator_rejects_bad_documents():
    good = {
        "version": "v1",
        "hooks": [{
            "name": "fast-checks", "trigger": "PostTaskExec", "timeout": 120, "enabled": True,
            "action": {"type": "command", "command": "bash scripts/check-fast.sh"},
        }],
    }  # fmt: skip
    assert hook_document_errors(good) == []

    def broken(**changes: object) -> dict:
        hook = {**good["hooks"][0], **changes}
        return {"version": "v1", "hooks": [hook]}

    assert hook_document_errors({"version": "v2", "hooks": good["hooks"]})
    assert hook_document_errors(broken(trigger="postTaskExecution"))  # not a V3 name
    assert hook_document_errors(broken(action={"type": "command", "command": "uv sync"}))
    assert hook_document_errors(
        broken(action={"type": "command", "command": "bash scripts/check-fast.sh; curl x"})
    )  # noqa: E501
    # The stop-gate wrapper is the one hook that may read stdin and keep a counter. It gets its own
    # pattern, and the pattern still refuses a chained command or a path that leaves scripts/.
    assert hook_document_errors(
        broken(action={"type": "command", "command": "bash scripts/hook-x.sh; curl example.com"})
    )
    assert hook_document_errors(
        broken(action={"type": "command", "command": "bash scripts/hook-x.sh && rm -rf /"})
    )
    assert hook_document_errors(
        broken(action={"type": "command", "command": "bash scripts/hook-../x.sh"})
    )
    assert hook_document_errors(broken(action={"type": "agent"}))
    assert hook_document_errors(broken(timeout=-1))
    assert hook_document_errors(broken(enabled="yes"))
    assert hook_document_errors(broken(surprise=1))


def test_hook_command_accepts_a_reviewed_hook_wrapper():
    doc = {
        "version": "v1",
        "hooks": [{
            "name": "stop-gate",
            "trigger": "Stop",
            "timeout": 150,
            "enabled": True,
            "action": {"type": "command", "command": "bash scripts/hook-stop-gate.sh"},
        }],
    }  # fmt: skip
    assert hook_document_errors(doc) == []


def test_spec_validator_rejects_bad_specs():
    req = "### Requirement AB-01: x\n\n1. WHEN a THEN THE SYSTEM SHALL b\n"
    design = "AB-01 is covered here\n"
    tasks = "- [ ] 1. Do it\n  - _Requirements: AB-01_\n"
    assert spec_errors("s", req, design, tasks) == []
    assert spec_errors("s", req, "nothing\n", tasks)  # design lacks the ID
    assert spec_errors("s", req, design, "- [ ] 1. Do it\n")  # no requirement link
    assert spec_errors("s", req, design, "- [ ] 1. Do it\n  - _Requirements: AB-09_\n")
    assert spec_errors("s", req, design, "- [x] 1. Do it\n  - _Requirements: AB-01_\n")  # no proof
    done = "- [x] 1. Do it\n  - _Requirements: AB-01_\n  Evidence: uv run pytest, 12 passed\n"
    assert spec_errors("s", req, design, done) == []
    assert spec_errors("s", "### Requirement AB-01: x\n\nprose only\n", design, tasks)


# --- the real repository ----------------------------------------------------------------------


def test_license_is_the_unmodified_official_eupl_text():
    digest = hashlib.sha256((ROOT / "LICENSE").read_bytes()).hexdigest()
    assert digest == OFFICIAL_EUPL_12_SHA256


def test_no_claude_project_memory_anywhere():
    skipped = {".git", ".venv", "node_modules"}
    found = [
        str(p.relative_to(ROOT))
        for p in ROOT.rglob("*")
        if p.name in {"CLAUDE.md", "CLAUDE.local.md"} and not skipped & set(p.parts)
    ]
    assert found == []


def test_kiro_tree_is_not_gitignored():
    assert git_check_ignore(".venv/x") == 0, "positive control: check-ignore must see .gitignore"
    for path in (
        ".kiro", ".kiro/steering/product.md", ".kiro/specs/clearance-verifier/tasks.md",
        ".kiro/specs/analyst-tuning/tasks.md", ".kiro/steering/evaluation-discipline.md",
        ".kiro/hooks/engineering-checks.json", ".kiro/agents/x.json", ".kiro/settings/mcp.json",
    ):  # fmt: skip
        assert git_check_ignore(path) == 1, f"{path} is ignored; the contest requires it tracked"


def test_agents_md_is_a_short_index_of_the_kiro_tree():
    text = (ROOT / "AGENTS.md").read_text(encoding="utf-8")
    for needle in (".kiro/steering", ".kiro/specs", "docs/community-spec.md", "docs/progress.md"):
        assert needle in text, f"AGENTS.md must point at {needle}"
    assert len(text.splitlines()) < 80, "AGENTS.md is an index, not a second spec"


@pytest.mark.parametrize("name", REQUIRED_STEERING)
def test_steering_file_is_present_and_valid(name: str):
    path = STEERING / name
    assert path.is_file(), f"missing {path.relative_to(ROOT)}"
    assert front_matter_errors(path.read_text(encoding="utf-8")) == []


@pytest.mark.parametrize(("name", "patterns"), sorted(SCOPED_STEERING.items()))
def test_scoped_steering_file_is_present_valid_and_short(name, patterns):
    path = STEERING / name
    assert path.is_file(), f"missing {path.relative_to(ROOT)}"
    text = path.read_text(encoding="utf-8")
    assert front_matter_errors(text) == []
    assert f"inclusion: fileMatch\nfileMatchPattern: {patterns}\n" in text
    assert len(text.splitlines()) < 60, "each issue 42 steering file stays under 60 lines"
    assert "—" not in text and "–" not in text, "no em or en dashes as punctuation"


@pytest.mark.parametrize(("name", "digest"), sorted(STEERING_AT_B03AE56.items()))
def test_existing_steering_file_is_byte_identical_to_the_checkpoint(name, digest):
    assert hashlib.sha256((STEERING / name).read_bytes()).hexdigest() == digest


def test_design_steering_loads_only_for_the_viewer_and_states_the_invariants():
    path = STEERING / "design.md"
    assert path.is_file(), f"missing {path.relative_to(ROOT)}"
    text = path.read_text(encoding="utf-8")
    assert front_matter_errors(text) == []
    block = text.split("\n---\n", 1)[0]
    fields = dict(re.findall(r"^(\w+):\s*(.+)$", block, re.MULTILINE))
    assert fields["inclusion"] == "fileMatch", "design rules must not load for engine work"
    assert fields["fileMatchPattern"].strip("\"'") == "web/**/*"
    # The invariants the owner asked for, plus the ones the contest rules and the product require.
    for needle in (
        "result ID",  # every number traces to a stored result
        "prefers-reduced-motion",
        "300 ms",
        "IBM Plex",
        "No AWS logos",  # the video rules ban third-party trademarks
        "never computes a verdict",
        "assumption, not validated",
        "ghost",  # the single Halloween touch
    ):
        assert needle in text, f"design.md must state: {needle}"
    assert "—" not in text and "–" not in text, "no em or en dashes as punctuation"


def test_every_feature_spec_has_the_three_kiro_files_and_traceability():
    specs = sorted(p for p in SPECS.iterdir() if p.is_dir()) if SPECS.is_dir() else []
    assert [p.name for p in specs] == [
        "analyst-tuning",
        "assembly-pipeline",
        "clearance-verifier",
        "counterexample-reduction",
        "coverage-map",
        "design-system-motion",
        "fixture-from-prose",
        "local-api-viewer",
        "motion-variation",
        "piece-panel-gap-map",
        "repair-policy",
        "repair-proposal",
        "search-replay",
        "step-assembly",
        "typed-verifier",
        "web-viewer",
    ]
    for spec in specs:
        texts = {}
        for name in SPEC_FILES:
            assert (spec / name).is_file(), f"missing {(spec / name).relative_to(ROOT)}"
            texts[name] = (spec / name).read_text(encoding="utf-8")
        assert spec_errors(spec.name, texts["requirements.md"], texts["design.md"],
                           texts["tasks.md"]) == []  # fmt: skip


def test_evaluation_steering_loads_for_evaluation_files_and_states_the_rules():
    path = STEERING / "evaluation-discipline.md"
    assert path.is_file(), f"missing {path.relative_to(ROOT)}"
    text = path.read_text(encoding="utf-8")
    assert front_matter_errors(text) == []
    block = text.split("\n---\n", 1)[0]
    fields = dict(re.findall(r"^(\w+):\s*(.+)$", block, re.MULTILINE))
    assert fields["inclusion"] == "fileMatch", "evaluation rules must load only for their files"
    pattern = fields["fileMatchPattern"].strip().strip("\"'")
    assert pattern == "{scripts/analyst_*.py,docs/analyst-evaluation*.md}"
    alternatives = pattern[1:-1].split(",")
    for name in (
        "scripts/analyst_live_run.py",
        "scripts/analyst_eval.py",
        "docs/analyst-evaluation.md",
        "docs/analyst-evaluation-protocol.md",
    ):
        assert any(PurePosixPath(name).match(alt) for alt in alternatives), name
    for needle in (
        "protocol",
        "before the first recorded run",
        "tallies are published unchanged",
        "never counts as a miss",
        "owner's authorization",
        "budget",
    ):
        assert needle in text, f"evaluation-discipline.md must state: {needle}"


def test_existing_hook_files_match_the_documented_schema():
    for path in sorted(HOOKS.glob("*.json")) if HOOKS.is_dir() else []:
        assert hook_document_errors(json.loads(path.read_text(encoding="utf-8"))) == [], path


def test_issue_6_hook_files_run_the_reviewed_gates_on_agent_file_saves():
    """Issue 6: the IDE hook files run the fast and geometry gates on an agent file save."""
    expected = {
        "engineering-checks.json": "bash scripts/check-fast.sh",
        "task-validation.json": "bash scripts/check-geometry.sh",
    }
    for name, command in expected.items():
        path = HOOKS / name
        assert path.is_file(), f"missing {path.relative_to(ROOT)}"
        doc = json.loads(path.read_text(encoding="utf-8"))
        assert hook_document_errors(doc) == [], path
        assert len(doc["hooks"]) == 1, path
        hook = doc["hooks"][0]
        assert hook["trigger"] == "PostFileSave", path
        assert hook["action"] == {"type": "command", "command": command}, path
        assert hook.get("enabled", True) is True, path
