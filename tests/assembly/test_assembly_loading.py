# SPDX-License-Identifier: EUPL-1.2
"""Loading a sidecar from disk: paths, hashes, size caps and the choice of solid.

A stub reader replaces the STEP importer, so these tests run without the kernel and show that every
refusal that precedes the kernel happens before the kernel is called.
"""

from __future__ import annotations

import builtins
import math
import os
import tempfile
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path
from typing import Any
from unittest import mock

import pytest
from assembly_sidecar_docs import SHA_A, text
from assembly_world import (
    BLOCK_BYTES,
    PIN_BYTES,
    FakeReader,
    good_document,
    info,
    named_solids,
    sha,
    write_world,
)
from hypothesis import HealthCheck, given, settings
from hypothesis import strategies as st

from tolerance_arena.assembly import sidecar as sc
from tolerance_arena.assembly import step_import as si
from tolerance_arena.assembly import types as t


def refused(path: Path, reader: FakeReader | None = None) -> sc.SidecarError:
    with pytest.raises(sc.SidecarError) as caught:
        sc.load_assembly(path, reader=reader or FakeReader())
    return caught.value


# --- the happy path -------------------------------------------------------------------------


def test_a_sidecar_loads_to_an_assembly_with_the_chosen_solids(tmp_path):
    path = write_world(tmp_path)
    reader = FakeReader(named_solids())
    assembly = sc.load_assembly(path, reader=reader)
    assert isinstance(assembly, t.Assembly)
    assert dict(assembly.parts) == {"pin": "pin.step#0", "block": "block.step#1"}
    assert assembly.joint.fixed_part == "block" and assembly.requirement.minimum_mm == 1.5
    assert assembly.id == "hinge.assembly"
    assert assembly.source == f"sidecar hinge.assembly.yaml sha256 {sha(path.read_bytes())}"
    assert reader.calls == [tmp_path / "pin.step", tmp_path / "block.step"]


def test_the_detail_lists_each_part_with_its_file_hash_and_solid(tmp_path):
    loaded = sc.load_assembly_detailed(write_world(tmp_path), reader=FakeReader(named_solids()))
    assert loaded.sidecar_sha256 == sha((tmp_path / "hinge.assembly.yaml").read_bytes())
    pin, block = loaded.parts
    assert (pin.id, pin.file, pin.sha256) == ("pin", "pin.step", sha(PIN_BYTES))
    assert block.solid.name == "block" and block.solid.index == 1
    assert pin.length_unit == "millimetre"
    assert loaded.assembly.parts["block"] == "block.step#1"


def test_the_default_reader_is_the_step_importer(tmp_path, monkeypatch):
    fake = FakeReader(named_solids())
    monkeypatch.setattr(si, "read_step", fake)
    sc.load_assembly(write_world(tmp_path))
    assert len(fake.calls) == 2


def test_a_sidecar_reached_through_a_symlinked_parent_still_loads(tmp_path):
    real = tmp_path / "real"
    write_world(real / "inner")
    (tmp_path / "alias").symlink_to(real, target_is_directory=True)
    assembly = sc.load_assembly(
        tmp_path / "alias" / "inner" / "hinge.assembly.yaml", reader=FakeReader(named_solids())
    )
    assert set(assembly.parts) == {"pin", "block"}


def test_a_sidecar_in_a_subfolder_resolves_files_below_it(tmp_path):
    folder = tmp_path / "w"
    path = write_world(folder)
    (folder / "parts").mkdir()
    (folder / "pin.step").rename(folder / "parts" / "pin.step")
    document = good_document()
    document["parts"][0]["step"]["file"] = "parts/pin.step"
    path.write_text(text(document), encoding="utf-8")
    reader = FakeReader(named_solids())
    sc.load_assembly(path, reader=reader)
    assert reader.calls[0] == folder / "parts" / "pin.step"


# --- the sidecar file itself ----------------------------------------------------------------


def test_a_missing_sidecar_is_refused_by_name(tmp_path):
    error = refused(tmp_path / "none.yaml")
    assert error.field == "sidecar" and "not found" in str(error)


def test_a_sidecar_that_is_a_symlink_is_refused(tmp_path):
    path = write_world(tmp_path)
    link = tmp_path / "link.yaml"
    link.symlink_to(path)
    error = refused(link)
    assert error.field == "sidecar" and "symbolic link" in str(error)


def test_a_sidecar_that_is_a_directory_is_refused(tmp_path):
    error = refused(tmp_path)
    assert error.field == "sidecar" and "regular file" in str(error)


def test_a_sidecar_over_one_mebibyte_is_refused_by_name(tmp_path):
    path = tmp_path / "big.yaml"
    path.write_bytes(b"#" * (sc.MAX_SIDECAR_BYTES + 1))
    error = refused(path)
    assert error.field == "sidecar" and str(sc.MAX_SIDECAR_BYTES) in str(error)


def test_a_sidecar_error_precedes_any_part_file_access(tmp_path):
    document = good_document()
    document["extras"] = 1
    path = write_world(tmp_path, document)
    reader = FakeReader()
    with record_filesystem() as seen:
        error = refused(path, reader)
    assert error.field == "extras" and reader.calls == []
    assert not [p for p in seen if p.endswith(".step")]


# --- paths ----------------------------------------------------------------------------------


def with_file(tmp_path: Path, relative: str) -> Path:
    document = good_document()
    document["parts"][0]["step"]["file"] = relative
    return write_world(tmp_path, document)


@pytest.mark.parametrize(
    ("relative", "word"),
    [
        ("/etc/passwd", "absolute"),
        ("../pin.step", ".."),
        ("a/../pin.step", ".."),
        ("./pin.step", "."),
        ("a//pin.step", "empty"),
        ("pin.step/", "empty"),
        ("a\\pin.step", "backslash"),
        ("pin\x00.step", "NUL"),
    ],
)
def test_an_unsafe_path_is_refused_by_name_before_the_reader(tmp_path, relative, word):
    reader = FakeReader()
    error = refused(with_file(tmp_path, relative), reader)
    assert error.field == "parts[0].step.file" and word in str(error)
    assert reader.calls == []


def test_a_file_outside_the_folder_is_never_touched(tmp_path):
    folder = tmp_path / "inside"
    (tmp_path / "outside.step").write_bytes(PIN_BYTES)
    path = with_file(folder, "../outside.step")
    with record_filesystem() as seen:
        error = refused(path)
    assert error.field == "parts[0].step.file"
    assert [p for p in seen if not inside(p, folder)] == []
    assert not any("outside.step" in p for p in seen)


def test_a_missing_part_file_is_refused_by_name(tmp_path):
    path = with_file(tmp_path, "ghost.step")
    error = refused(path)
    assert error.field == "parts[0].step.file" and "not found" in str(error)


def test_a_part_file_that_is_a_directory_is_refused(tmp_path):
    path = with_file(tmp_path, "adir")
    (tmp_path / "adir").mkdir()
    error = refused(path)
    assert error.field == "parts[0].step.file" and "regular file" in str(error)


def test_a_symlinked_part_file_is_refused_and_not_opened(tmp_path):
    path = with_file(tmp_path, "link.step")
    (tmp_path / "link.step").symlink_to(tmp_path / "pin.step")
    reader = FakeReader()
    with record_filesystem() as seen:
        error = refused(path, reader)
    assert error.field == "parts[0].step.file" and "symbolic link" in str(error)
    assert reader.calls == [] and not any(p.endswith("link.step") and "open" in p for p in seen)


def test_a_symlinked_directory_component_is_refused(tmp_path):
    elsewhere = tmp_path / "elsewhere"
    elsewhere.mkdir()
    (elsewhere / "pin.step").write_bytes(PIN_BYTES)
    folder = tmp_path / "w"
    path = with_file(folder, "sub/pin.step")
    (folder / "sub").symlink_to(elsewhere, target_is_directory=True)
    reader = FakeReader()
    error = refused(path, reader)
    assert error.field == "parts[0].step.file" and "symbolic link" in str(error)
    assert reader.calls == []


# --- hashes ---------------------------------------------------------------------------------


def test_a_hash_mismatch_is_refused_by_name_and_the_reader_never_runs(tmp_path):
    document = good_document()
    document["parts"][1]["step"]["sha256"] = SHA_A
    path = write_world(tmp_path, document)
    reader = FakeReader(named_solids())
    error = refused(path, reader)
    assert error.field == "parts[1].step.sha256" and "does not match" in str(error)
    assert sha(BLOCK_BYTES) in str(error) and SHA_A in str(error)
    assert reader.calls == []  # not even the first part, whose hash is right


def test_the_pinned_hash_is_compared_to_the_bytes_of_the_file_on_disk(tmp_path):
    path = write_world(tmp_path)
    (tmp_path / "pin.step").write_bytes(PIN_BYTES + b" ")
    error = refused(path)
    assert error.field == "parts[0].step.sha256"


# --- size -----------------------------------------------------------------------------------


def sparse(path: Path, size: int) -> None:
    with open(path, "wb") as handle:
        handle.truncate(size)


def test_a_part_file_over_the_cap_is_refused_unread_and_one_at_the_cap_is_read(tmp_path):
    path = with_file(tmp_path, "huge.step")
    sparse(tmp_path / "huge.step", si.MAX_STEP_BYTES + 1)
    reader = FakeReader()
    with record_filesystem() as seen:
        error = refused(path, reader)
    assert error.field == "parts[0].step.file" and str(si.MAX_STEP_BYTES) in str(error)
    assert reader.calls == [] and not any(p.endswith("huge.step") and "open" in p for p in seen)

    sparse(tmp_path / "huge.step", si.MAX_STEP_BYTES)
    document = good_document()
    document["parts"][0]["step"].update(
        file="huge.step", sha256=sha(bytes(si.MAX_STEP_BYTES)), solid=0
    )
    path.write_text(text(document), encoding="utf-8")
    sc.load_assembly(path, reader=FakeReader(named_solids()))


def test_the_step_file_cap_is_fifty_million_bytes():
    assert si.MAX_STEP_BYTES == 50_000_000


def test_read_bounded_refuses_an_oversized_file_without_reading_it(tmp_path):
    path = tmp_path / "f.bin"
    path.write_bytes(b"x" * 11)
    with mock.patch.object(os, "read", side_effect=AssertionError("read")):
        with pytest.raises(si.StepImportError) as caught:
            si.read_bounded(path, 10)
    assert "11" in str(caught.value) and "10" in str(caught.value)
    path.write_bytes(b"x" * 10)
    assert si.read_bounded(path, 10) == b"x" * 10


def test_read_bounded_reads_at_most_one_byte_past_the_limit(tmp_path):
    """A file that grows after the size check is still refused, never read in full."""
    path = tmp_path / "f.bin"
    path.write_bytes(b"x" * 10)
    real_lstat = os.lstat

    class Small:
        def __init__(self, real: os.stat_result) -> None:
            self.st_mode = real.st_mode
            self.st_size = 3  # the size check sees an old, smaller size

    with mock.patch.object(os, "lstat", lambda p, *a, **k: Small(real_lstat(p, *a, **k))):
        with pytest.raises(si.StepImportError) as caught:
            si.read_bounded(path, 5)
    assert "grew" in str(caught.value)


# --- parts and solids -----------------------------------------------------------------------


def test_an_index_out_of_range_is_refused_by_name(tmp_path):
    document = good_document()
    document["parts"][0]["step"]["solid"] = 1
    error = refused(write_world(tmp_path, document), FakeReader(named_solids()))
    assert error.field == "parts[0].step.solid" and "1 solid" in str(error)


def test_an_unknown_solid_name_is_refused_by_name(tmp_path):
    document = good_document()
    document["parts"][1]["step"]["solid"] = "nope"
    error = refused(write_world(tmp_path, document), FakeReader(named_solids()))
    assert error.field == "parts[1].step.solid" and "no solid named" in str(error)


def test_an_ambiguous_solid_name_is_refused_by_name(tmp_path):
    solids = {"pin.step": [info(0, "pin")], "block.step": [info(0, "block"), info(1, "block")]}
    error = refused(write_world(tmp_path), FakeReader(solids))
    assert error.field == "parts[1].step.solid" and "2 solids named" in str(error)


@pytest.mark.parametrize(
    "bad",
    [
        {"valid": False},
        {"volume": 0.0},
        {"volume": -1.0},
        {"volume": math.nan},
        {"volume": math.inf},
        {"hi": (math.inf, 1.0, 1.0)},
        {"lo": (math.nan, 0.0, 0.0)},
    ],
    ids=["invalid", "zero", "negative", "nan", "inf", "box-inf", "box-nan"],
)
def test_an_unusable_solid_is_refused_by_name(tmp_path, bad):
    kwargs: dict[str, Any] = {}
    if "valid" in bad:
        kwargs["valid"] = bad["valid"]
    if "volume" in bad:
        kwargs["volume"] = bad["volume"]
    box = {key: bad[key] for key in ("lo", "hi") if key in bad}
    solids = {"pin.step": [info(0, "pin", **kwargs, **box)], "block.step": [info(0, "block")]}
    error = refused(write_world(tmp_path), FakeReader(solids))
    assert error.field == "parts[0].step.solid"


def test_a_step_import_failure_is_refused_naming_the_file(tmp_path):
    def reader(path: Path) -> si.StepContent:
        raise si.StepImportError("declares no length unit")

    path = write_world(tmp_path)
    with pytest.raises(sc.SidecarError) as caught:
        sc.load_assembly(path, reader=reader)
    assert caught.value.field == "parts[0].step.file"
    assert "declares no length unit" in str(caught.value)


def test_a_reader_that_returns_fewer_solids_than_it_lists_is_refused(tmp_path):
    def reader(path: Path) -> si.StepContent:
        return si.StepContent(
            inspection=si.StepInspection("millimetre", 1.0, (info(0, "a"), info(1, "b"))),
            solids=("only one",),
        )

    with pytest.raises(sc.SidecarError) as caught:
        sc.load_assembly(write_world(tmp_path), reader=reader)
    assert caught.value.field == "parts[0].step.file"


# --- helpers for the properties -------------------------------------------------------------


@contextmanager
def record_filesystem() -> Iterator[list[str]]:
    """Every path passed to ``os.open``, ``os.stat``, ``os.lstat`` and ``open``, normalised.

    An entry is ``open:<path>`` for ``os.open`` and ``open``, and the bare path for a stat.
    """
    seen: list[str] = []
    real_open, real_stat, real_lstat, real_builtin = os.open, os.stat, os.lstat, builtins.open

    def norm(path: Any) -> str:
        return os.path.normpath(os.path.abspath(os.fsdecode(path)))

    def os_open(path: Any, *args: Any, **kwargs: Any) -> int:
        seen.append("open:" + norm(path))
        return real_open(path, *args, **kwargs)

    def os_stat(path: Any, *args: Any, **kwargs: Any) -> Any:
        if not isinstance(path, int):
            seen.append(norm(path))
        return real_stat(path, *args, **kwargs)

    def os_lstat(path: Any, *args: Any, **kwargs: Any) -> Any:
        seen.append(norm(path))
        return real_lstat(path, *args, **kwargs)

    def builtin_open(path: Any, *args: Any, **kwargs: Any) -> Any:
        if not isinstance(path, int):
            seen.append("open:" + norm(path))
        return real_builtin(path, *args, **kwargs)

    with (
        mock.patch.object(os, "open", os_open),
        mock.patch.object(os, "stat", os_stat),
        mock.patch.object(os, "lstat", os_lstat),
        mock.patch.object(builtins, "open", builtin_open),
    ):
        yield seen


def inside(entry: str, folder: Path) -> bool:
    path = entry.removeprefix("open:")
    root = os.path.normpath(os.path.abspath(folder))
    return path == root or path.startswith(root + os.sep)


# --- properties -----------------------------------------------------------------------------


@pytest.fixture(scope="module")
def world(tmp_path_factory: pytest.TempPathFactory) -> dict[str, Path]:
    base = tmp_path_factory.mktemp("world")
    folder = base / "folder"
    elsewhere = base / "elsewhere"
    elsewhere.mkdir()
    (elsewhere / "outside.step").write_bytes(PIN_BYTES)
    (base / "outside.step").write_bytes(PIN_BYTES)
    write_world(folder)
    (folder / "linkdir").symlink_to(elsewhere, target_is_directory=True)
    (folder / "link.step").symlink_to(base / "outside.step")
    return {"base": base, "folder": folder}


def bad_paths(base: Path) -> st.SearchStrategy[str]:
    names = st.sampled_from(["outside.step", "pin.step", "x.step", "elsewhere/outside.step"])
    return st.one_of(
        st.builds(lambda n, name: "../" * n + name, st.integers(1, 4), names),
        st.builds(lambda name: "sub/../../" + name, names),
        st.sampled_from(["/etc/passwd", str(base / "outside.step"), "/", "//x"]),
        st.builds(lambda name: "./" + name, names),
        st.builds(lambda name: "sub//" + name, names),
        st.builds(lambda name: name + "/", names),
        st.builds(lambda a, b: f"{a}\\{b}", names, names),
        st.builds(lambda name: name.replace(".", "\x00."), names),
        st.sampled_from(["linkdir/outside.step", "link.step", "linkdir"]),
    )


@settings(
    max_examples=120, deadline=None, suppress_health_check=[HealthCheck.function_scoped_fixture]
)
@given(data=st.data())
def test_property_no_path_outside_the_folder_is_opened(world, data):
    relative = data.draw(bad_paths(world["base"]))
    folder = world["folder"]
    document = good_document()
    document["parts"][0]["step"]["file"] = relative
    path = folder / "probe.assembly.yaml"
    path.write_text(text(document), encoding="utf-8")
    reader = FakeReader()
    with record_filesystem() as seen:
        error = refused(path, reader)
    assert error.field == "parts[0].step.file"
    assert reader.calls == []
    assert [entry for entry in seen if not inside(entry, folder)] == []
    outside_opens = [entry for entry in seen if entry.startswith("open:") and "elsewhere" in entry]
    assert outside_opens == []


@settings(max_examples=60, deadline=None)
@given(
    data=st.binary(min_size=1, max_size=300),
    position=st.integers(min_value=0, max_value=10_000),
    flip=st.integers(min_value=1, max_value=255),
)
def test_property_a_changed_byte_is_refused_before_the_reader(data, position, flip):
    changed_bytes = bytearray(data)
    changed_bytes[position % len(data)] ^= flip
    assert sha(bytes(changed_bytes)) != sha(data)
    with tempfile.TemporaryDirectory() as folder:
        base = Path(folder)
        document = good_document()
        document["parts"][0]["step"].update(file="a.step", sha256=sha(data))
        path = write_world(base, document)
        (base / "a.step").write_bytes(bytes(changed_bytes))
        reader = FakeReader(named_solids())
        error = refused(path, reader)
        assert error.field == "parts[0].step.sha256"
        assert reader.calls == []
        (base / "a.step").write_bytes(data)
        assert sc.load_assembly(path, reader=FakeReader(named_solids()))


@settings(max_examples=6, deadline=None)
@given(extra=st.integers(min_value=1, max_value=5_000_000))
def test_property_an_oversized_file_is_refused_unread(extra):
    with tempfile.TemporaryDirectory() as folder:
        base = Path(folder)
        document = good_document()
        document["parts"][0]["step"]["file"] = "big.step"
        path = write_world(base, document)
        sparse(base / "big.step", si.MAX_STEP_BYTES + extra)
        reader = FakeReader()
        with record_filesystem() as seen:
            error = refused(path, reader)
        assert error.field == "parts[0].step.file"
        assert reader.calls == []
        assert not any(entry == "open:" + str(base / "big.step") for entry in seen)


@settings(max_examples=100, deadline=None)
@given(
    count=st.integers(min_value=1, max_value=5),
    names=st.lists(st.sampled_from(["a", "b", "c"]), min_size=5, max_size=5),
    pick=st.integers(min_value=-1, max_value=7),
    by_name=st.booleans(),
    wanted=st.sampled_from(["a", "b", "c", "z"]),
)
def test_property_a_solid_is_chosen_by_index_or_unique_name(count, names, pick, by_name, wanted):
    listed = [info(i, names[i]) for i in range(count)]
    with tempfile.TemporaryDirectory() as folder:
        document = good_document()
        selector: int | str = wanted if by_name else pick
        document["parts"][1]["step"]["solid"] = selector
        if not by_name and pick < 0:
            return  # a negative index never reaches the loader: the parser refuses it
        path = write_world(Path(folder), document)
        reader = FakeReader({"block.step": listed})
        matches = [item for item in listed if item.name == wanted]
        if by_name and len(matches) == 1:
            chosen = sc.load_assembly(path, reader=reader).parts["block"]
            assert chosen == f"block.step#{matches[0].index}"
        elif not by_name and pick < count:
            assert sc.load_assembly(path, reader=reader).parts["block"] == f"block.step#{pick}"
        else:
            assert refused(path, reader).field == "parts[1].step.solid"


@settings(max_examples=30, deadline=None)
@given(st.binary(min_size=0, max_size=64))
def test_property_loading_twice_gives_equal_assemblies(extra):
    with tempfile.TemporaryDirectory() as folder:
        base = Path(folder)
        document = good_document()
        path = write_world(base, document)
        (base / "notes.txt").write_bytes(extra)  # an unrelated file changes nothing
        first = sc.load_assembly(path, reader=FakeReader(named_solids()))
        second = sc.load_assembly(path, reader=FakeReader(named_solids()))
        assert first == second and first.source == second.source


class _NoEnvironment(dict):
    """An environment that fails on any read; writes pass so pytest's own bookkeeping works."""

    def _refuse(self, *args: Any, **kwargs: Any) -> Any:
        raise AssertionError("the loader read the environment")

    get = __getitem__ = __contains__ = __iter__ = items = keys = copy = _refuse


def test_the_loader_never_reads_the_environment(tmp_path):
    path = write_world(tmp_path)
    with mock.patch.object(os, "environ", _NoEnvironment()):
        assembly = sc.load_assembly(path, reader=FakeReader(named_solids()))
    assert set(assembly.parts) == {"pin", "block"}
